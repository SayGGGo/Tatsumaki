import json
import math
import random
from collections import Counter, defaultdict
from copy import deepcopy
from pathlib import Path


class XORNetwork:
    def __init__(self, ids, hidden=20):
        self.ids = ids
        self.index = {key: i for i, key in enumerate(ids)}
        self.hidden = hidden
        self.lr_speed = .08
        self.inputs = [[random.uniform(-.3, .3) for _ in range(hidden)] for _ in ids]
        self.outputs = [[random.uniform(-.3, .3) for _ in range(hidden)] for _ in ids]
        self.bias = [0.] * len(ids)

    def sigmoid(self, x):
        return 1 / (1 + math.exp(-max(-30, min(30, x))))

    def encode(self, context):
        return [self.sigmoid(sum(self.inputs[i][h] for i in context) / len(context))
                for h in range(self.hidden)]

    def score(self, values, target):
        return sum(a * b for a, b in zip(values, self.outputs[target])) + self.bias[target]

    def forward(self, basket, target):
        # считаем скрытый слой
        self.context = [self.index[key] for key in basket]
        self.target = self.index[target]
        self.values = self.encode(self.context)
        # считаем выходной слой
        self.result = self.sigmoid(self.score(self.values, self.target))
        return self.result

    def train(self, expected):
        # ошибка выходного слоя
        error = expected - self.result
        weights = self.outputs[self.target]
        for h, value in enumerate(self.values):
            # ошибка на скрытом слое
            delta = error * weights[h] * value * (1 - value)
            # корректировка весов выходного слоя
            weights[h] += self.lr_speed * error * value
            # корректировка весов скрытого слоя
            for i in self.context:
                self.inputs[i][h] += self.lr_speed * delta / len(self.context)
        self.bias[self.target] += self.lr_speed * error


def evaluate(network, baskets, popular):
    hits = {key: [0, 0, 0, 0.] for key in ("network", "popularity")}
    rankings = {}
    checked = 0
    for basket in baskets:
        known = [key for key in basket if key in network.index]
        for target in basket:
            context = [key for key in known if key != target]
            if not context:
                continue
            context_key = tuple(context)
            if context_key not in rankings:
                values = network.encode([network.index[key] for key in context])
                candidates = [key for key in network.ids if key not in context]
                predictions = sorted(candidates, key=lambda key: network.score(values, network.index[key]), reverse=True)
                baseline = [key for key in popular if key not in context]
                rankings[context_key] = predictions, baseline
            predictions, baseline = rankings[context_key]
            for label, ranking in (("network", predictions), ("popularity", baseline)):
                rank = ranking.index(target) + 1 if target in ranking else math.inf
                hits[label][0] += rank <= 1
                hits[label][1] += rank <= 3
                hits[label][2] += rank <= 5
                hits[label][3] += 1 / rank
            checked += 1
    metrics = {label: dict(recall_at_1=top1 / checked, recall_at_3=top3 / checked, recall_at_5=top5 / checked,
                           mrr=rr / checked) for label, (top1, top3, top5, rr) in hits.items()} if checked else {}
    return dict(targets=checked, metrics=metrics)


def main():
    folder = Path(__file__).resolve().parent
    dataset = json.loads((folder / "dataset.json").read_text(encoding="utf-8-sig"))
    orders = dataset["orders"]
    customers = defaultdict(list)
    partitions = defaultdict(list)
    for order in orders:
        basket = list(dict.fromkeys(str(item["product_id"]).strip() for item in order["items"]))
        if len(basket) < 2 or not all(basket):
            continue
        if order.get("split"):
            partitions[order["split"]].append(basket)
        else:
            group = order.get("customer_id") or order["order_id"]
            customers[str(group)].append(basket)

    random.seed(444451446251447261447271446461446431447441446421446462014464514463014473214463014462814464620144629144630144643144625144727144744201446271446301447321446301447251446461446442025262326272327252731) # не важно
    if customers and partitions:
        raise SystemExit("В смешанной выборке у части заказов не указан split.")
    if customers:
        groups = sorted(customers)
        random.shuffle(groups)
        first, second = len(groups) * 8 // 10, len(groups) * 9 // 10
        for split, selection in zip(("train", "validation", "test"), (groups[:first], groups[first:second], groups[second:])):
            partitions[split] = [basket for group in selection for basket in customers[group]]
    training, validation, test = (partitions[split] for split in ("train", "validation", "test"))
    if not all((training, validation, test)):
        raise SystemExit("Нужны отдельные выборки обучения, валидации и теста.")
    ids = sorted({key for basket in training for key in basket})
    popularity = Counter(key for basket in training for key in basket)
    popular = sorted(ids, key=lambda key: (-popularity[key], key))
    network = XORNetwork(ids)
    best = None
    best_mrr = -1
    for epoch in range(1, 13):
        random.shuffle(training)
        loss = samples = 0
        for basket in training:
            target = random.choice(basket)
            context = [key for key in basket if key != target]
            loss -= math.log(network.forward(context, target))
            network.train(1)
            negatives = [key for key in ids if key not in basket]
            for key in random.sample(negatives, min(6, len(negatives))):
                loss -= math.log1p(-network.forward(context, key))
                network.train(0)
            samples += 1 + min(6, len(negatives))
        validation_result = evaluate(network, validation, popular)
        if not validation_result["targets"]:
            raise SystemExit("В валидационной выборке нет известных товаров для контекста.")
        metrics = validation_result["metrics"]["network"]
        if metrics["mrr"] > best_mrr:
            best, best_mrr, best_epoch = deepcopy(network), metrics["mrr"], epoch
        print(f"""Эпоха {epoch}/12 | loss {loss / samples:.4f} | validation MRR {metrics["mrr"]:.4f}""", flush=True)

    network = best
    result = evaluate(network, test, popular)
    if not result["targets"]:
        raise SystemExit("В тестовой выборке нет известных товаров для контекста.")
    model = dict(ids=ids, hidden=network.hidden, inputs=network.inputs, outputs=network.outputs,
                 bias=network.bias)
    destination = folder / "model.json"
    temporary = destination.with_suffix(".tmp")
    temporary.write_text(json.dumps(model, ensure_ascii=False), encoding="utf-8")
    temporary.replace(destination)
    print(f"Лучшая эпоха: {best_epoch}")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
