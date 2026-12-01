# --- импорты ---
import uuid
import math
import os
from functools import lru_cache
import json
from pathlib import Path
import textwrap
import shutil
import sys
import unicodedata
import re
import ctypes
import time
import webbrowser
import hashlib
import hmac
import secrets


# --- аккаунты ---
class AccountStore: # 10% ai code
    def __init__(self, path):
        self.path = Path(path)

    def read(self):
        if self.path.exists():
            return json.loads(self.path.read_text(encoding="utf-8"))
        users = {}
        users["admin@saydef.ru"] = self.record("admin@saydef.ru", os.getenv("TATSUMAKI_ADMIN_PASSWORD", "admin"), "admin")
        self.write(users)
        return users

    def write(self, users):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(users, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(self.path)

    def hash(self, password, salt):
        return hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1).hex()

    def record(self, name, password, role="customer"):
        salt = secrets.token_bytes(16)
        return dict(name=name, salt=salt.hex(), digest=self.hash(password, salt), role=role, profile={})

    def register(self, name, password):
        name = name.strip().casefold()
        if len(name)>120 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", name):
            raise ValueError("Введите корректную электронную почту")
        if len(password)<8:
            raise ValueError("Пароль должен содержать минимум 8 символов")
        users=self.read()
        if name in users or any(name in user.get("previous_emails",[]) for user in users.values()):
            raise ValueError("Этот логин уже занят")
        users[name]=self.record(name,password)
        self.write(users)
        return name

    def login(self, name, password):
        name=name.strip().casefold()
        if name=="admin":
            name="admin@saydef.ru"
        row=self.read().get(name)
        digest=self.hash(password,bytes.fromhex(row["salt"]) if row else bytes(16))
        if not row or not hmac.compare_digest(digest,row["digest"]):
            raise ValueError("Неверный логин или пароль")
        if row.get("banned"):
            raise ValueError("Аккаунт заблокирован")
        return name


# --- консоль и ввод ---
def terminal_size(): # 50% ai code

    if os.name == "nt":
        from ctypes import wintypes
        class ConsoleInfo(ctypes.Structure):
            _fields_ = [("size", wintypes._COORD), ("cursor", wintypes._COORD),
                        ("attributes", wintypes.WORD), ("window", wintypes.SMALL_RECT),
                        ("maximum", wintypes._COORD)]
        info = ConsoleInfo()
        kernel = ctypes.windll.kernel32
        kernel.GetStdHandle.restype = wintypes.HANDLE
        if kernel.GetConsoleScreenBufferInfo(kernel.GetStdHandle(-11), ctypes.byref(info)):
            return os.terminal_size((max(1, info.window.Right - info.window.Left + 1),
                                     max(1, info.window.Bottom - info.window.Top + 1)))
    try:
        return os.get_terminal_size(sys.stdout.fileno())
    except (OSError, ValueError):
        return os.terminal_size((80, 24))


def clip_ansi(row, width):
    parts = []
    visible = 0
    for token in re.findall(r"\x1b\[[0-9;]*m|[^\x1b]", row):
        if token.startswith("\x1b["):
            parts.append(token)
        elif visible + (0 if unicodedata.combining(token) else 2 if unicodedata.east_asian_width(token) in ("W", "F") else 1) <= width:
            parts.append(token)
            visible += 0 if unicodedata.combining(token) else 2 if unicodedata.east_asian_width(token) in ("W", "F") else 1
    return "".join(parts) + "\033[0m"


def frame_update(frame, previous, width, height, resized=False):
    rows = frame.split("\n")[:height]
    rows = [clip_ansi(row, width) for row in rows]
    rows += [""] * (height - len(rows))
    old = previous if previous is not None else []
    commands = ["\033[2J"] if resized else []
    for index, row in enumerate(rows):
        if resized or index >= len(old) or old[index] != row:
            commands.append(f"\033[{index + 1};1H{row}\033[K")
    return "".join(commands), rows


class MouseInput: # 90% ai code
    def __init__(self):
        self.position = (-1, -1)
        self.actions = []
        self.buttons = 0
        self.enabled = False
        if os.name != "nt":
            return
        from ctypes import wintypes as w
        class MouseEvent(ctypes.Structure):
            _fields_ = [("position", w._COORD), ("buttons", w.DWORD),
                        ("control", w.DWORD), ("flags", w.DWORD)]
        class Event(ctypes.Union):
            _fields_ = [("mouse", MouseEvent), ("raw", ctypes.c_byte * 16)]
        class Record(ctypes.Structure):
            _fields_ = [("kind", w.WORD), ("event", Event)]
        self.Record = Record
        self.kernel = ctypes.windll.kernel32
        self.kernel.GetStdHandle.restype = w.HANDLE
        self.handle = self.kernel.GetStdHandle(-10)
        self.mode = w.DWORD()
        if self.kernel.GetConsoleMode(self.handle, ctypes.byref(self.mode)):
            mode = (self.mode.value | 0x0080 | 0x0010 | 0x0008) & ~0x0040 & ~0x0200
            self.enabled = bool(self.kernel.SetConsoleMode(self.handle, mode))

    def poll(self):
        if self.enabled:
            count = ctypes.c_ulong()
            if self.kernel.GetNumberOfConsoleInputEvents(self.handle, ctypes.byref(count)) and count.value:
                records = (self.Record * min(count.value, 128))()
                read = ctypes.c_ulong()
                if self.kernel.ReadConsoleInputW(self.handle, records, len(records), ctypes.byref(read)):
                    for record in records[:read.value]:
                        if record.kind == 2:
                            pos = record.event.mouse.position
                            self.position = (pos.X, pos.Y)
                            event=record.event.mouse
                            if event.flags==1:
                                self.actions.append(("move",self.position))
                            if event.flags==0 and event.buttons&1 and not self.buttons&1:
                                self.actions.append(("click",self.position))
                            if not event.buttons&1 and self.buttons&1:
                                self.actions.append(("release",self.position))
                            if event.flags==4:
                                amount=ctypes.c_short((event.buttons>>16)&0xffff).value
                                self.actions.append(("wheel",1 if amount>0 else -1,self.position))
                            self.buttons=event.buttons&0xffff
                        elif record.kind==1:
                            raw=bytes(record.event.raw)

                            if int.from_bytes(raw[:4],"little"):
                                key=int.from_bytes(raw[6:8],"little")
                                character=int.from_bytes(raw[10:12],"little")
                                controls=int.from_bytes(raw[12:16],"little")
                                if key==70 and controls&12:
                                    self.actions.append(("search",))
                                elif key in (8,9,13,27,33,34,35,36,37,38,39,40,46):
                                    self.actions.append(("key",key))
                                elif character>=32 and not controls&12:
                                    repeat=max(1,min(64,int.from_bytes(raw[4:6],"little")))
                                    self.actions.extend(("text",chr(character),key) for _ in range(repeat))
        return self.position

    def drain(self):
        actions,self.actions=self.actions,[]
        return actions

    def close(self):
        if self.enabled:
            self.kernel.SetConsoleMode(self.handle, self.mode.value)


def ease(amount):
    low,high=0.0,1.0
    for _ in range(16):
        t=(low+high)/2
        x=3*(1-t)**2*t*.25+3*(1-t)*t*t*.25+t**3
        if x<amount:
            low=t
        else:
            high=t
    t=(low+high)/2
    return 3*(1-t)**2*t*.1+3*(1-t)*t*t+t**3


class HoverAnimation: # 5% ai code
    def __init__(self):
        self.states={}
        self.reduced=os.environ.get("TATSUMAKI_REDUCED_MOTION")=="1"

    def update(self,target,now):
        levels={}
        for name in set(self.states) | ({target} if target else set()):
            state=self.states.setdefault(name,[0.,0.,0.,now])
            value,start,goal,began=state
            desired=1. if name==target else 0.
            duration=.18 if goal else .22
            progress=min(1.,max(0.,(now-began)/duration))
            value=start+(goal-start)*ease(progress) if progress<1 else goal
            if desired!=goal:
                start,goal,began=value,desired,now
            if self.reduced:
                value=goal
            self.states[name]=[value,start,goal,began]
            levels[name]=value
        return levels




# --- интерфейс и заказы ---
class Theme: # 0% ai code
    gray = "90"
    dim = "37"
    white = "97"
    accent = (237, 125, 49)
    logos = (("⣶⡶⠶⣶⣶⡶⠶⣶  ⢀⣀⡀   ⣠⣖   ⣀⡀              ⢀⡀  ⣀     ⣀⣀  ⠈⢻⣿⡇     ⠐⢿⠇ ", "⠉  ⣿⣿⡇ ⠈⠰⢿⣏⣉⣿⣷ ⢙⣿⡟⠉⠰⣿⣭⣭⣽⣛⠈⢻⣿⡇⠉⣿⣿ ⠈⢻⣿⡞⠛⣿⣷⠛⢻⣿⡆ ⠾⣿⣉⣹⣿⡆ ⢸⣿⣇⣽⣿⡟⠉ ⢙⣿⡇ ", " ⢀⣴⣿⣿⣧⡄ ⠰⣿⣯⡤⢿⣿⡴⠈⢿⣷⡼⠂⡿⢭⣍⣹⡿ ⠸⣿⣧⡴⢿⣿⣤⢠⣾⣿⣇⢠⣿⣿⡄⣼⣿⣧⡄⢾⣿⣥⠼⣿⣧⢆⣼⣿⣯⠉⣿⣿⣦⣄⣴⣿⣷⡄"),) # не используется

def blend(start, end, amount):
    return tuple((round(a + (b - a) * amount) for a, b in zip(start, end)))

def foreground(rgb):
    return "38;2;" + ";".join(map(str, rgb))

class Canvas: # 50% ai code
    def __init__(self, width, height, mouse=(-1, -1), hover=1.0):
        self.width, self.height = (max(1, width), max(1, height))
        self.rows = [[" "] * self.width for _ in range(self.height)]
        self.colors = [[Theme.gray] * self.width for _ in range(self.height)]
        self.mouse, self.hover = (mouse, hover)

    def text(self, x, y, value, color=Theme.dim):
        if 0 <= y < self.height:
            offset = 0
            for char in value:
                cells = 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1
                if 0 <= x + offset and x + offset + cells <= self.width:
                    self.rows[y][x + offset] = char
                    self.colors[y][x + offset] = color
                    if cells == 2:
                        self.rows[y][x + offset + 1] = ""
                        self.colors[y][x + offset + 1] = color
                offset += cells

    def hovered(self, x, y, width, height=1):
        return x <= self.mouse[0] < x + width and y <= self.mouse[1] < y + height

    def level(self, name, x, y, width, height=1):
        if isinstance(self.hover, dict):
            return self.hover.get(name, 0.0)
        return self.hover if self.hovered(x, y, width, height) else 0.0

    def fill_style(self, x, y, width, height, style):
        for row in range(max(0, y), min(self.height, y + height)):
            for col in range(max(0, x), min(self.width, x + width)):
                self.colors[row][col] = style

    def rectangle(self, x, y, width, height, color=Theme.gray, radius=1):
        radius = min(radius, height // 2, width // 4)
        if radius > 1:
            for row in range(height):
                cut = corner_inset(row, height, radius)
                span = width - cut * 2
                if row in (0, height - 1):
                    edge = ("╭", "╮") if row == 0 else ("╰", "╯")
                    line = edge[0] + "─" * (span - 2) + edge[1]
                else:
                    distance = min(row, height - 1 - row)
                    next_row = row + (1 if row < height // 2 else -1)
                    inset = cut - corner_inset(next_row, height, radius)
                    stroke = "╱" if row < height // 2 else "╲"
                    mirrored = "╲" if row < height // 2 else "╱"
                    edge_size = max(1, inset)
                    line = (stroke * edge_size + " " * max(0, span - edge_size * 2) + mirrored * edge_size
                            if distance < radius and inset else "│" + " " * (span - 2) + "│")
                self.text(x + cut, y + row, line[:span], color)
            return
        if width < 2 or height < 2:
            self.text(x, y, "─" * max(0, width), color)
            return
        self.text(x, y, "╭" + "─" * (width - 2) + "╮", color)
        for row in range(1, height - 1):
            self.text(x, y + row, "│" + " " * (width - 2) + "│", color)
        self.text(x, y + height - 1, "╰" + "─" * (width - 2) + "╯", color)

    def capsule(self, x, y, width, height):
        self.rectangle(x, y, width, height)

    def logo(self, x, y, lines):
        for row, line in enumerate(lines):
            self.text(x, y + row, line, Theme.dim)

    def render(self):
        result = []
        for row, colors in zip(self.rows, self.colors):
            length = len(row)
            while length and row[length - 1] == " " and ("48;" not in colors[length - 1]):
                length -= 1
            line, active = ([], None)
            for char, color in zip(row[:length], colors[:length]):
                if color != active:
                    line.append(f"\x1b[0;{color}m")
                    active = color
                line.append(char)
            result.append("".join(line) + "\x1b[0m")
        return "\n".join(result)


def corner_inset(row, height, radius):
    depth = max(0, radius - min(row, height - 1 - row) - .5)
    return round(radius * 1.65 * (1 - math.sqrt(1 - (depth / radius) ** 2))) if radius else 0


class LargeTerminal:
    def __init__(self, path):
        self.font = json.loads(path.read_text(encoding="utf-8"))
        self.previous = []
        self.size = None

    def layout(self, size):
        width, height = size
        scale = max(1, min(width // 112, height // 40))
        return width // scale, height // scale

    def position(self, position, size, layout):
        return tuple(((value + 1) * logical - 1) // physical
                     for value, physical, logical in zip(position, size, layout))

    @lru_cache(maxsize=8192)
    def glyph(self, char, width, height):
        if char == " ":
            return (" " * width,) * height
        if char in ("▀", "▄", "█"):
            return tuple(("█" if char == "█" or (2 * row < height) == (char == "▀") else " ") * width
                         for row in range(height))
        if "\u2800" <= char <= "\u28ff":
            dots = ord(char) - 0x2800
            positions = ((1, 8), (2, 16), (4, 32), (64, 128))
            return tuple("".join("█" if dots & positions[y * 4 // height][x * 2 // width] else " "
                                 for x in range(width)) for y in range(height))
        if char in "─━│┃╭╮╰╯┌┐└┘╱╲":
            thickness = max(1, min(width, height) // 5)
            strips = []
            for y in range(height):
                line = []
                for x in range(width):
                    horizontal = abs(y - height // 2) < thickness
                    vertical = abs(x - width // 2) < thickness
                    stroke = (
                        char in "─━" and horizontal or char in "│┃" and vertical
                        or char in "╭┌╰└" and horizontal and x >= width // 2
                        or char in "╮┐╯┘" and horizontal and x <= width // 2
                        or char in "╭┌╮┐" and vertical and y >= height // 2
                        or char in "╰└╯┘" and vertical and y <= height // 2
                        or char == "╱" and abs(x - (width - 1 - y * width // height)) < thickness
                        or char == "╲" and abs(x - y * width // height) < thickness
                    )
                    line.append("█" if stroke else " ")
                strips.append("".join(line))
            return tuple(strips)
        bitmap = self.font.get(char, self.font["?"])
        columns = [1 << (x * 15 // width) for x in range(width)]
        return tuple("".join("█" if bitmap[y * 21 // height] & bit else " " for bit in columns)
                     for y in range(height))

    def frame(self, canvas, size):
        width, height = size
        resized = size != self.size or len(self.previous) != canvas.height
        commands = ["\033[2J"] if resized else []
        self.size = size
        previous = []
        edges = [width * col // canvas.width for col in range(canvas.width + 1)]
        for index, (row, colors) in enumerate(zip(canvas.rows, canvas.colors)):
            signature = tuple(row), tuple(colors)
            previous.append(signature)
            if not resized and signature == self.previous[index]:
                continue
            start = height * index // canvas.height
            end = height * (index + 1) // canvas.height
            strips = [[] for _ in range(end - start)]
            current = None
            for col, (char, color) in enumerate(zip(row, colors)):
                if not char:
                    continue
                if "48;" not in color:
                    color += ";48;2;16;16;16"
                cells = 2 if col + 1 < len(row) and row[col + 1] == "" else 1
                glyph = self.glyph(char, edges[col + cells] - edges[col], len(strips))
                for strip, part in zip(strips, glyph):
                    if color != current:
                        strip.append(f"\033[0;{color}m")
                    strip.append(part)
                current = color
            for screen_row, strip in enumerate(strips, start + 1):
                commands.append(f"\033[{screen_row};1H{''.join(strip)}\033[0m")
        self.previous = previous
        return "".join(commands)


def money(value):
    return format(value, ",.0f").replace(",", " ") + " ₽"

def style(fg, bg=None):
    result = foreground(fg)
    if bg is not None:
        result += ";48;2;" + ";".join(map(str, bg))
    return result

class Button: # 20% ai code
    def __init__(self, app, compact=False):
        self.app = app
        self.label = "⇥" if compact else "⇥ Войти"
        self.width = len(self.label) + 4
        self.height = 3

    def draw(self, canvas, x, y, compact=False):
        height = 1 if compact else 3
        level = canvas.level("login", x, y, self.width, height)
        bg = blend((16, 16, 16), Theme.accent, level)
        fg = blend((185, 185, 185), (28, 19, 13), level)
        if compact:
            canvas.text(x, y, (" " + self.label + " ").center(self.width), style(fg, bg))
        else:
            edge = blend((95, 95, 95), Theme.accent, level)
            canvas.rectangle(x, y, self.width, 3, style(edge, bg))
            canvas.text(x + 1, y + 1, " " * (self.width - 2), style(fg, bg))
            canvas.text(x + 2, y + 1, self.label, style(fg, bg))

class CategoryBar: # 20% ai code
    def __init__(self, app):
        self.app = app

    def layout(self, width, height):
        if width < 20 or height < 9:
            return []
        left, right, y, start, end, maximum = self.app.categories_geometry(width, height)
        if not 0 <= y < height-1:return []
        items = [("categories:prev", "‹", left, y, 3), ("categories:next", "›", right - 3, y, 3)]
        x = start - round(self.app.state["cat_scroll"])
        for index, label in enumerate(self.app.categories):
            size = len(label) + 4
            if x + size > start and x < end:
                items.append(("category:" + str(index), label, x, y, size))
            x += size + 1
        return items

    def draw(self, canvas):
        left, right, y, start, end, maximum = self.app.categories_geometry(canvas.width, canvas.height)
        if not 0 <= y < canvas.height-1:return
        canvas.text(left,y," "*(right-left),style((200,200,200),(18,18,19)))
        for name, label, x, y, size in self.layout(canvas.width, canvas.height):
            level = canvas.level(name, x, y, size)
            selected = not self.app.state.get("query") and name == "category:" + str(self.app.state["category"])
            disabled = name == "categories:prev" and self.app.state["cat_scroll"] < 0.5 or (name == "categories:next" and self.app.state["cat_scroll"] >= maximum - 0.5)
            if disabled:
                level = 0.0
            bg = blend((54, 36, 24) if selected else (24, 24, 24), (83, 48, 25), level)
            fg = blend((255,235,215) if selected else (165, 165, 165), Theme.accent, level)
            if disabled:
                fg = (65, 65, 65)
            text = (" " + label + " " if name.startswith("categories:") else "‹ " + label + " ›").center(size)
            low, high = (left, right) if name.startswith("categories:") else (start, end)
            begin = max(0, low - x)
            finish = min(len(text), high - x)
            pad = self.app.category_padding(canvas.height)
            for row in range(max(0, y - pad), min(canvas.height - 1, y + pad + 1)):
                cut = min(size // 4, corner_inset(row - y + pad, 2 * pad + 1, pad))
                left_edge, right_edge = max(begin, cut), min(finish, size - cut)
                if left_edge < right_edge:
                    value = text[left_edge:right_edge] if row == y else " " * (right_edge - left_edge)
                    canvas.text(x + left_edge, row, value, style(fg, bg))

    def hit_test(self, width, height, position):
        mx, my = position
        left, right, y, start, end, maximum = self.app.categories_geometry(width, height)
        for name, label, x, y, size in self.layout(width, height):
            if name.startswith("category:") and (not start <= mx < end):
                continue
            if abs(my - y) <= self.app.category_padding(height) and x <= mx < x + size:
                return name
        return None

class ProductGrid: # 20% ai code
    def __init__(self, app):
        self.app = app

    def visible(self, width, height):
        left, panel, top, viewport = self.app.geometry(width, height)
        scroll = round(self.app.state["scroll"])
        items = []
        for section in self.app.document(width, height)[0]:
            for p, x, y, size in section["cards"]:
                sy = top + y - scroll + (round((1 - self.app.state.get("results_progress", 1.0)) * 2) if self.app.state.get("query") else 0)
                if sy + self.app.catalog_card_metrics(height)[2] > top and sy < height - 1:
                    items.append((p, x, sy, size))
        return items

    def draw(self, canvas):
        left, panel, top, viewport = self.app.geometry(canvas.width, canvas.height)
        scroll = round(self.app.state["scroll"])
        for section in self.app.document(canvas.width, canvas.height)[0]:
            sy = top + section["y"] - scroll
            if top <= sy < canvas.height - 1:
                canvas.text(left, sy, section.get("title", self.app.categories[section["index"]])[:panel], Theme.white)
        for p, x, y, size in self.visible(canvas.width, canvas.height):
            self.app.draw_card(canvas, p, x, y, size, top, canvas.height - 1,
                               self.app.catalog_card_metrics(canvas.height))
        self.scrollbar(canvas)

    def scrollbar(self, canvas):
        left, panel, top, viewport = self.app.geometry(canvas.width, canvas.height)
        total = self.app.document(canvas.width, canvas.height)[1]
        maximum = self.app.scroll_max(canvas.width, canvas.height)
        if maximum <= 0:
            return
        thumb = max(1, round(viewport * viewport / total))
        offset = round((viewport - thumb) * self.app.state["scroll"] / maximum)
        for n in range(viewport):
            active = offset <= n < offset + thumb
            hover = canvas.level("scrollbar", canvas.width - 1, top, 1, viewport)
            color = blend(Theme.accent, (255, 183, 120), hover) if active else (55, 55, 55)
            canvas.text(canvas.width - 1, top + n, "┃" if active else "│", style(color))

    def hit_test(self, width, height, position):
        mx, my = position
        left, panel, top, viewport = self.app.geometry(width, height)
        if mx == width - 1 and top <= my < height - 1:
            return "scrollbar"
        if not top <= my < height - 1:
            return None
        photo, button, card_height = self.app.catalog_card_metrics(height)
        for p, x, y, size in self.visible(width, height):
            pid = str(p["id"])
            if x <= mx < x + size and y + photo + 5 <= my < y + card_height:
                if self.app.quantity(pid):
                    if mx < x + 3:
                        return "minus:" + pid
                    if mx >= x + size - 3:
                        return "plus:" + pid
                    return "product:" + pid
                return "buy:" + pid
            if x <= mx < x + size and y <= my < y + card_height:
                return "product:" + pid
        return None

class ProductPopup: # 70% ai code
    def __init__(self, app):
        self.app = app
    def geometry(self, width, height):
        w = min(112, max(8, width - 4))
        h = min(36, max(6, height - 2))
        return ((width-w)//2,(height-h)//2,w,h)

    def controls(self, width, height):
        x, y, w, h = self.geometry(width, height)
        bw = max(4, min(32, w - 18))
        bx = x + w - 2 - bw
        qty_y = y + h - 2
        return (qty_y, bx, y + h - 2, bw, y + h - 6)

    def content(self, width, height):
        modal = self.app.state["modal"]
        p = self.app.by_id[modal["pid"]]
        details = self.app.configured_details(p, modal)
        x, y, w, h = self.geometry(width, height)
        wide = w >= 76
        left = x + 2
        start = y + 3
        image_width = min(36, (w - 7) // 2) if wide else min(40, w - 4)
        text_x = left + image_width + 3 if wide else left
        text_width = max(4, x + w - 2 - text_x)
        items = []
        halves="пицца" in p["name"].casefold() and "половин" in p["name"].casefold()
        row = 0 if wide else (5 if halves else 9)

        def lines(value, color=Theme.dim):
            nonlocal row
            for line in textwrap.wrap(str(value), text_width) or [""]:
                items.append(("text", line, text_x, row, text_width, color))
                row += 1
        lines(p["name"], Theme.white)
        description=details.get("description")
        if description and not halves:lines(description,Theme.dim)
        if details.get("consist") and not halves:
            lines("Состав: " + details["consist"], Theme.gray)
        info = details.get("info", {})
        if info.get("weight"):
            lines("Вес: " + str(info["weight"]), Theme.gray)
        nutrients = [label + ": " + str(info[key]) for label, key in [("Б", "proteins_100"), ("Ж", "fats_100"), ("У", "carbohydrates_100"), ("ккал", "calories_100")] if info.get(key)]
        if nutrients and not halves:
            lines("На 100 г · " + " / ".join(nutrients), Theme.gray)
        if p.get("avg_score") and not halves:
            lines(f"Оценка {p["avg_score"]:.1f} · {p.get("scores_count", 0)} отзывов", Theme.gray)
        if not halves:row += 1
        for group in self.app.active_groups(p, modal["choices"]):
            mods = [m for m in p.get("available_modifiers", []) if m["group_id"] == group["id"]]
            if not mods:
                continue
            count = sum((modal["choices"].get(str(m["id"]), 0) for m in mods))
            maximum = group.get("max_count") or len(mods)
            lines(f"{group.get("title") or "Порция / вариант"} · {count}/{maximum}", style(Theme.accent))
            for m in mods:
                selected = modal["choices"].get(str(m["id"]), 0)
                marker = f"[{selected}]" if selected else "[ ]"
                label = marker + " " + m["name"] + " · " + money(m.get("price", 0))
                items.append(("option:" + str(m["id"]), textwrap.shorten(label, width=text_width, placeholder="…"), text_x, row, text_width, selected))
                row += 1
            row += 1
        if halves:
            if description:lines(description)
            if details.get("consist"):lines("Состав: "+details["consist"],Theme.gray)
            if nutrients:lines("На 100 г · "+" / ".join(nutrients),Theme.gray)
            if p.get("avg_score"):lines(f"Оценка {p["avg_score"]:.1f}",Theme.gray)
        comments = p.get("possible_kitchen_comments") or []
        if comments:
            lines("Пожелания кухне", style(Theme.accent))
            for comment in comments:
                label = ("[✓] " if comment["id"] in modal["comments"] else "[ ] ") + comment["title"]
                items.append(("comment:" + str(comment["id"]), label, text_x, row, text_width, 0))
                row += 1
        return (items, max(row, 9), text_x, text_width, start, image_width, wide)

    def draw(self, canvas):
        modal = self.app.state["modal"]
        p = self.app.by_id[modal["pid"]]
        self.app.dim_backdrop(canvas)
        x, y, w, h = self.geometry(canvas.width, canvas.height)
        for cy in range(y, y + h):
            canvas.text(x, cy, " " * w, style((210, 210, 210), (22, 22, 22)))
        canvas.rectangle(x, y, w, h, style((95, 95, 95), (22, 22, 22)))
        canvas.text(x + 2, y + 1, textwrap.shorten(p["name"], width=max(3, w - 9), placeholder="…"), Theme.white)
        close = canvas.level("modal:close", x + w - 5, y + 1, 3)
        canvas.text(x + w - 5, y + 1, " × ", style(blend((170, 170, 170), Theme.accent, close), (32, 32, 32)))
        items, total, tx, tw, start, iw, wide = self.content(canvas.width, canvas.height)
        qty_y, bx, button_y, bw, bottom = self.controls(canvas.width, canvas.height)
        top = start
        available = max(1, bottom - top)
        maximum = max(0, total - available)
        modal["target"] = max(0, min(maximum, modal["target"]))
        modal["scroll"] = max(0, min(maximum, modal["scroll"]))
        offset = round(modal["scroll"])
        groups = {g["id"]: g for g in self.app.active_groups(p, modal["choices"])}
        preview = next((m.get("photo") for m, n in self.app.selected_options(p, modal) if not groups[m["group_id"]].get("is_complement")), p.get("photo"))
        if wide:
            self.app.picture(canvas, self.app.images.get(preview) or self.app.product_pixels(p), x + 2, top, iw, min(10, available), top, bottom, solid=True)
            if top + 11 < bottom:
                canvas.text(x + 2, top + 11, str(self.app.configured_details(p, modal).get("info", {}).get("weight", "")), Theme.gray)
        else:
            self.app.picture(canvas, self.app.images.get(preview) or self.app.product_pixels(p), x + 2, top - offset, iw, 4 if "пицца" in p["name"].casefold() and "половин" in p["name"].casefold() else 7, top, bottom, solid=True)
        for name, label, px, row, size, extra in items:
            sy = top + row - offset
            if not top <= sy < bottom:
                continue
            if name == "text":
                canvas.text(px, sy, label[:size], extra)
            else:
                level = canvas.level(name, px, sy, size)
                selected = bool(extra) or (name.startswith("comment:") and int(name.split(":")[1]) in modal["comments"])
                bg = blend((42, 32, 24) if selected else (28, 28, 28), (73, 43, 24), level)
                fg = blend((255,235,215) if selected else (185, 185, 185), Theme.accent, level)
                self.app.pill(canvas,px,sy,size,label,fg,bg,(22,22,22),align_left=True)
                if name.startswith("option:") and extra:
                    canvas.text(px + size - 3, sy, "− ", style(Theme.accent, bg))
        if maximum:
            thumb = max(1, round(available * available / total))
            position = round((available - thumb) * modal["scroll"] / maximum)
            for n in range(available):
                canvas.text(x + w - 2, top + n, "┃" if position <= n < position + thumb else "│", style(Theme.accent if position <= n < position + thumb else (65, 65, 65)))
        invalid = self.app.selection_error(p, modal)
        error = modal.get("error") or invalid
        if error:
            canvas.text(x+2,bottom+1,error[:w-4],style((215,145,95)))
        self.app.pill(canvas,bx-12,qty_y,10,f"−  {modal["quantity"]}  +",(230,223,216),(47,43,39),(22,22,22))
        amount = self.app.quantity(modal["pid"])
        if amount:
            cart_y = y + h - 4
            exact = self.app.modal_cart_line()
            label = "Этот вариант: " + str(exact[1]["quantity"]) if exact else "Другие варианты: " + str(amount)
            canvas.text(x + 2, cart_y, label[:max(1, w - 14)], style(Theme.accent))
            self.app.control(canvas, "modal:cartminus", "−", x + w - 11, cart_y, 3)
            self.app.control(canvas, "modal:cartplus", "+", x + w - 7, cart_y, 3)
        label = "Выберите варианты" if invalid else "В корзину · " + money(self.app.configured_price(p, modal) * modal["quantity"])
        level = canvas.level("modal:add", bx, button_y, bw)
        bg = blend((150, 77, 30), Theme.accent, level) if not invalid else (50, 43, 37)
        self.app.pill(canvas,bx,button_y,bw,label,(255,240,225) if not invalid else (160,149,140),bg,(22,22,22))

    def hit_test(self, width, height, position):
        x, y, w, h = self.geometry(width, height)
        mx, my = position
        if not x <= mx < x + w or not y <= my < y + h:
            return "modal:outside"
        if x + w - 5 <= mx < x + w - 2 and my == y + 1:
            return "modal:close"
        qty_y, bx, button_y, bw, bottom = self.controls(width, height)
        if my == qty_y:
            if bx - 12 <= mx < bx - 9:
                return "modal:minus"
            if bx - 6 <= mx < bx - 2:
                return "modal:plus"
        if my == button_y and bx <= mx < bx + bw:
            return "modal:add"
        if self.app.quantity(self.app.state["modal"]["pid"]) and my == y + h - 4:
            if x + w - 11 <= mx < x + w - 8:
                return "modal:cartminus"
            if x + w - 7 <= mx < x + w - 4:
                return "modal:cartplus"
        items, total, tx, tw, start, iw, wide = self.content(width, height)
        if not start <= my < bottom:
            return None
        for name, label, px, row, size, extra in items:
            sy = start + row - round(self.app.state["modal"]["scroll"])
            if name != "text" and my == sy and (px <= mx < px + size):
                if name.startswith("option:") and extra and (mx >= px + size - 3):
                    return "remove:" + name.split(":")[1]
                return name
        return None

def normalized(value):
    return " ".join(value.casefold().replace("ё", "е").split())

def matches(product, query):
    corpus = normalized(" ".join((str(product.get(k) or "") for k in ("name", "description", "consist"))))
    return all((token in corpus for token in normalized(query).split()))

def bounce(value, velocity, target, delta):
    for _ in range(max(1, math.ceil(delta / 0.008))):
        step = delta / max(1, math.ceil(delta / 0.008))
        velocity += (-100 * (value - target) - 10 * velocity) * step
        value += velocity * step
    if abs(value - target) < 0.002 and abs(velocity) < 0.01:
        return (target, 0.0)
    return (value, velocity)

class FloatingMenu: # 10% ai code
    def __init__(self, app):
        self.app = app

    def layout(self, width, height=24):
        panel = self.app.panel_width(width)
        left = (width - panel) // 2 + 1
        end = (width + panel) // 2 - 1
        top, rows, _ = self.app.header_geometry(height)
        row = top + rows // 2
        padding = min(rows // 2, max(0, (width - 100) // 35))
        count = sum((item["quantity"] for item in self.app.state["cart"].values()))
        if width < 70:
            items = [("service", "≡", 3), ("brand", "Tatsumaki" if width >= 38 else "T", 9 if width >= 38 else 1), ("location", "Д/С", 4), ("login", "Я" if self.app.state.get("account") else "Вход", 4), ("cart", f"К:{count}", max(4, len(str(count)) + 2))]
        else:
            address = self.app.state["address"] if self.app.state["delivery"] == "delivery" else self.app.selected_department().get("address", "Ресторан")
            address = address or "Укажите адрес"
            items = [("service", "≡", 3), ("brand", "Tatsumaki", 9), ("delivery", "Доставка", 10), ("pickup", "Самовывоз", 11)]
            reserve = 10 + max(10, len(str(count)) + 9) + 2
            room = end - left - sum((size + 1 for _, _, size in items)) - reserve
            if room >= 8:
                room = min(room, 46)
                items.append(("location", textwrap.shorten(self.app.state["city"] + ", " + address, width=room, placeholder="…"), room))
            else:
                items.append(("location", "Адрес", 7))
            items += [("login", "Аккаунт" if self.app.state.get("account") else "Войти", 7), ("cart", f"Корзина {count}", max(10, len(str(count)) + 9))]
        result = []
        x = left + padding
        remaining = end - x - sum(size + 1 for _, _, size in items)
        padding = min(padding, max(0, remaining // (2 * len(items) + 1)))
        for name, label, size in items:
            size += padding * 2
            if name == "login" and width >= 100:
                cart_size = items[-1][2] + padding * 2
                x = max(x, end - padding - size - cart_size - 1)
            if x + size > end:
                break
            result.append((name, label, x, row, size))
            x += size + 1
        return result

    def draw(self, canvas):
        y, rows, cy = self.app.header_geometry(canvas.height)
        panel = self.app.panel_width(canvas.width)
        left = (canvas.width - panel) // 2
        canvas.rectangle(left, y, panel, min(rows, canvas.height), style((85, 78, 70)), radius=max(1, rows // 3))
        for name, label, x, row, size in self.layout(canvas.width, canvas.height):
            if name == "brand":
                canvas.text(x, row, label.center(size), "1;" + Theme.white)
            else:
                selected = name == self.app.state["delivery"]
                depth = max(0, (rows - 3) // 2)
                self.app.control(canvas, name, label, x, row, size, selected, depth)

    def hit_test(self, width, height, position):
        mx, my = position
        for name, label, x, row, size in self.layout(width, height):
            if x <= mx < x + size and abs(my - row) <= max(0, (self.app.header_geometry(height)[1] - 3) // 2):
                return name
        return None

class Banner: # 10% ai code / images ai
    def __init__(self, app):
        self.app = app

    def draw(self, canvas):
        if self.app.state["query"] or not self.app.banners:
            return
        left, panel, top, viewport = self.app.geometry(canvas.width, canvas.height)
        y = top + self.app.active_order_space() - round(self.app.state["scroll"])
        banner = self.app.banners[self.app.state["banner"] % len(self.app.banners)]
        fade = min(1.0, self.app.state["banner_fade"])
        image_height=self.app.banner_height(canvas.width,canvas.height)
        def overlay(text,x,row):
            for offset,char in enumerate(text):
                if char.isspace() or not left<=x+offset<left+panel:
                    continue
                sx=min(119,(x+offset-left)*120//panel)
                sy=min(23,(row-y)*24//image_height)
                upper=banner["pixels"][sy*120+sx]
                lower=banner["pixels"][min(23,sy+1)*120+sx]
                bg=tuple(round((a+b)*fade/2) for a,b in zip(upper,lower))
                light=.2126*bg[0]+.7152*bg[1]+.0722*bg[2]
                fg=(26,20,17) if light>148 else (255,240,222)
                canvas.text(x+offset,row,char,style(fg,bg))

        for row in range(image_height):
            if not top <= y + row < canvas.height - 1:
                continue
            cut = corner_inset(row, image_height, min(9, image_height // 4))
            for col in range(cut, panel - cut):
                sx = min(119, col * 120 // panel)
                sy = min(23, row * 24 // image_height)
                a = banner["pixels"][sy * 120 + sx]
                b = banner["pixels"][min(23, sy + 1) * 120 + sx]
                a = tuple((round(v * fade) for v in a))
                b = tuple((round(v * fade) for v in b))
                canvas.text(left + col, y + row, "▀", style(a, b))
        headline = banner.get("headline", [])
        scale=min(4,max(1,image_height//10),max(1,(panel-8)//max(1,len(headline[0])))) if headline else 1
        if headline and len(headline[0])*scale < panel - 6:
            for n,line in enumerate(headline):
                enlarged="".join(c*scale for c in line) if scale>1 else line
                for dy in range(scale):
                    row=y+1+n*scale+dy
                    if top<=row<canvas.height-1:
                        overlay(enlarged,left+3,row)
            title_row=y+min(image_height-1,len(headline)*scale+2)
        else:
            title_row = y + 3
        if top <= title_row < canvas.height - 1:
            overlay(banner["title"][:max(1,panel-6)],left+3,title_row)
        if top <= y + image_height < canvas.height - 1:
            self.app.control(canvas, "banner:prev", "‹", left, y + image_height, 3)
            canvas.text(left + 5, y + image_height, " ".join(("●" if n == self.app.state["banner"] else "·" for n in range(len(self.app.banners)))), style(Theme.accent))
            self.app.control(canvas, "banner:next", "›", left + panel - 3, y + image_height, 3)

    def hit_test(self, width, height, position):
        if self.app.state["query"]:
            return None
        left, panel, top, viewport = self.app.geometry(width, height)
        y = top + self.app.active_order_space() - round(self.app.state["scroll"])
        mx, my = position
        if not top<=my<height-1:return None
        image_height=self.app.banner_height(width,height)
        if my == y + image_height:
            if left <= mx < left + 3:
                return "banner:prev"
            if left + panel - 3 <= mx < left + panel:
                return "banner:next"
        if left <= mx < left + panel and max(top, y) <= my < y + image_height:
            return "banner:open"
        return None

def virtual_character(key):
    if os.name == "nt":
        import ctypes
        user = ctypes.windll.user32
        state = (ctypes.c_ubyte * 256)()
        out = ctypes.create_unicode_buffer(8)
        user.GetKeyboardState(state)
        count = user.ToUnicode(key, user.MapVirtualKeyW(key, 0), state, out, 8, 0)
        if count > 0:
            return out.value
    return chr(key).lower() if 32 <= key <= 126 else ""

class CartView: # 0% ai code (ura)
    def __init__(self, app):
        self.app = app

    def layout(self, width, height, preview=False):
        if preview:
            w = min(48, max(12, width - 4))
            x = max(0, width - w - 2)
            y = self.app.header_geometry(height)[0] + self.app.header_geometry(height)[1]
            h = min(21, max(6, height - y - 2))
            top = y + 2
            bottom = y + h - 3
            rise = round((1 - self.app.state["peek_progress"]) * 3)
            y += rise
            top += rise
            bottom += rise
            offset = self.app.state["peek_offset"]
            step = 5 if w < 36 else 4
        else:
            x, panel, top, viewport = self.app.geometry(width, height)
            w = panel
            y = top
            h = max(1, height - y - 1)
            top = y + 3
            bottom = height - (2 if self.app.state["cart"] else 1)
            offset = round(self.app.state["cart_scroll"])
            step = 5
        return (x, y, w, h, top, bottom, offset, step)

    def recommendations_layout(self, width, height):
        x, y, w, h, top, bottom, offset, step = self.layout(width, height)
        base = top + len(self.app.state["cart"]) * step + 3 - offset
        size = min(28, max(10, (w - 4) // max(1, min(4, w // 25))))
        count = max(1, min(4, (w + 2) // (size + 2)))
        products = self.app.recommendations()
        maximum = max(0, len(products) - count)
        self.app.state["rec_start"] = max(0, min(maximum, self.app.state["rec_start"]))
        return (products[self.app.state["rec_start"]:self.app.state["rec_start"] + count], x, base, size, count, maximum)

    def draw(self, canvas, preview=False):
        x, y, w, h, top, bottom, offset, step = self.layout(canvas.width, canvas.height, preview)
        if preview:
            canvas.rectangle(x, y, w, h, style((92, 74, 60), (23, 23, 23)))
            canvas.text(x + 2, y + 1, "Ваша корзина", Theme.white)
        else:
            canvas.text(x, y, "‹ Меню", style(Theme.accent))
            canvas.text(x + 9, y, "Корзина", Theme.white)
            self.app.control(canvas, "cart:clear", "Очистить", x + w - 10, y, 10)
        lines = list(self.app.state["cart"].values())
        if not lines:
            message = "Корзина пока пуста"
            canvas.text(x + 2, top + 1, message[:max(1, w - 4)], Theme.dim)
            if not preview:
                self.app.control(canvas, "cart:back", "Выбрать блюда", x + 2, top + 3, min(w - 4, 20))
        for index, item in enumerate(lines):
            row = top + index * step - offset
            if row + step < top or row >= bottom:
                continue
            p = self.app.by_id.get(item["pid"])
            if not p:
                continue
            photo_width = min(10, max(3, w // 5))
            photo_height = 3 if not preview else 2
            self.app.picture(canvas, self.app.product_pixels(p), x + 1, row, photo_width, photo_height, top, bottom)
            tx = x + photo_width + 3
            space = max(1, w - photo_width - 5)
            if top <= row < bottom:
                canvas.text(tx, row, item["name"][:space], Theme.dim)
            if top <= row + 1 < bottom:
                canvas.text(tx, row + 1, self.app.line_description(item)[:space], Theme.gray)
            line_y = row + (3 if preview and w < 36 else 2)
            if top <= line_y < bottom:
                price_x = x + 1 if w < 40 else tx
                canvas.text(price_x, line_y, money(item["price"] * item["quantity"])[:max(1, x + w - 13 - price_x)], Theme.white)
                self.app.control(canvas, f"line:-:{index}", "−", x + w - 12, line_y, 3)
                canvas.text(x + w - 8, line_y, str(item["quantity"]).center(3), Theme.white)
                self.app.control(canvas, f"line:+:{index}", "+", x + w - 4, line_y, 3)
        if preview:
            self.app.control(canvas, "cart:open", "В корзину · " + money(self.app.cart_total()), x + 2, y + h - 2, w - 4, True)
            total_height = len(lines) * step
            available = max(1, bottom - top)
            if total_height > available:
                thumb = max(1, round(available * available / total_height))
                at = round((available - thumb) * offset / max(1, total_height - available))
                for n in range(available):
                    canvas.text(x + w - 1, top + n, "┃" if at <= n < at + thumb else "│", style(Theme.accent if at <= n < at + thumb else (65, 65, 65)))
        else:
            products, rx, base, size, count, maximum = self.recommendations_layout(canvas.width, canvas.height)
            title_y = base - 2
            if products and top <= title_y < bottom:
                canvas.text(rx, title_y, "Возможно, вам понравится"[:w - 8], Theme.white)
                self.app.control(canvas, "rec:prev", "‹", rx + w - 7, title_y, 3)
                self.app.control(canvas, "rec:next", "›", rx + w - 3, title_y, 3)
            for n, p in enumerate(products):
                self.app.draw_card(canvas, p, rx + n * (size + 2), base, size, top, bottom)
            if lines:
                total = money(self.app.cart_total())
                label = "Оформить заказ · " + total
                canvas.text(x, bottom, ("Итого " + total)[:max(0,w-len(label)-3)], Theme.white)
                self.app.control(canvas,"cart:details",label,max(x,x+w-len(label)-2),bottom,min(w,len(label)+2),True)

    def hit_test(self, width, height, position, preview=False):
        mx, my = position
        x, y, w, h, top, bottom, offset, step = self.layout(width, height, preview)
        if preview and (not x <= mx < x + w) or (preview and (not y <= my < y + h)):
            return None
        if preview and my == y + h - 2 and (x + 2 <= mx < x + w - 2):
            return "cart:open"
        if not preview and my == y:
            if x <= mx < x + 7:
                return "cart:back"
            if x + w - 10 <= mx < x + w:
                return "cart:clear"
        label = "Оформить заказ · " + money(self.app.cart_total())
        if not preview and self.app.state["cart"] and my == bottom and max(x,x+w-len(label)-2) <= mx < x+w:
            return "cart:details"
        for index, item in enumerate(self.app.state["cart"].values()):
            row = top + index * step - offset
            if not top <= my < bottom:
                continue
            if my == row + (3 if preview and w < 36 else 2):
                if x + w - 12 <= mx < x + w - 9:
                    return f"line:-:{index}"
                if x + w - 4 <= mx < x + w - 1:
                    return f"line:+:{index}"
            if x + 1 <= mx < x + w - 1 and row <= my < row + 3:
                return "product:" + item["pid"]
        if not preview:
            products, rx, base, size, count, maximum = self.recommendations_layout(width, height)
            if products and my == base - 2:
                if rx + w - 7 <= mx < rx + w - 4:
                    return "rec:prev"
                if rx + w - 3 <= mx < rx + w:
                    return "rec:next"
            if max(top, base) <= my < min(bottom, base + 12):
                for n, p in enumerate(products):
                    px = rx + n * (size + 2)
                    if px <= mx < px + size:
                        if my == base + 11:
                            return ("plus:" if self.app.quantity(str(p["id"])) else "buy:") + str(p["id"])
                        return "product:" + str(p["id"])
        return None

class Tatsumaki: # inits 0%, next +-50%

    def __init__(self):
        self.root = Path(__file__).resolve().parent
        self.full_width = False
        self.data = json.loads((self.root / "data" / "menu.json").read_text(encoding="utf-8-sig"))
        self.products = self.data["products"]
        self.by_id = {str(p["id"]): p for p in self.products}
        self.category_data = [c for c in self.data["categories"] if any((c["id"] in p.get("categories_ids", []) for p in self.products))]
        self.categories = [c["title"].strip() for c in self.category_data]
        self.images = json.loads((self.root / "data" / "menu_images.json").read_text(encoding="utf-8")) if (self.root / "data" / "menu_images.json").exists() else {}
        self.state = {"category": 0, "scroll": 0.0, "target_scroll": 0.0, "cat_scroll": 0.0, "cat_target": 0.0, "compression": 0.0, "cart": {}, "modal": None, "version": 0, "drag": None, "jump_category": None}
        self.locations = json.loads((self.root / "data" / "locations.json").read_text(encoding="utf-8"))
        self.banners = json.loads((self.root / "data" / "banners.json").read_text(encoding="utf-8"))
        model_path = self.root / "tools" / "model.json"
        self.model = json.loads(model_path.read_text(encoding="utf-8")) if model_path.exists() else {"ids": []}
        self.model_index = {pid: i for i, pid in enumerate(self.model["ids"])}
        self.state.update(page="catalog", dialog=None, delivery="delivery", city="Кемерово", address="", department=157, search_active=False, search_progress=0.0, search_velocity=0.0, query="", query_input="", query_age=0.0, results_progress=1.0, results_velocity=0.0, cart_scroll=0.0, cart_target=0.0, rec_start=0, peek_progress=0.0, peek_wanted=False, peek_offset=0, banner=0, banner_time=0.0, banner_fade=1.0, badges={}, input_focus=None, external=None, clock=0.0, street="", house="", apartment="", phone="", form_error="", banner_hover=False)
        self.state.update(recipient="", checkout=False, order_id="", receipt={}, peek_hold=0.0)
        self.state["search_cursor"] = 0
        self.state.update(account=None, auth_name="", auth_password="", auth_focus="name", auth_mode="login", auth_error="", auth_confirm="")


    def header_geometry(self, height):
        rows = min(height, min(41, 3 + 2 * max(0, (height - 35) // 32)))
        return 0, rows, rows + 1

    def panel_width(self, width):
        return width if self.full_width else max(1, round(width * 0.95))

    def geometry(self, width, height):
        panel = self.panel_width(width)
        left = (width - panel) // 2
        top = self.header_geometry(height)[2] + 2
        return (left, panel, top, max(1, height - top - 1))

    def scroll_max(self, width, height):
        return max(0, self.document(width, height)[1] - self.geometry(width, height)[3])

    def categories_geometry(self, width, height):
        left, panel, _, _ = self.geometry(width, height)
        pinned = self.header_geometry(height)[2] + self.category_padding(height)
        y = pinned
        if self.banners and not self.state["query"]:
            y = max(pinned,pinned+5+self.banner_height(width,height)+self.active_order_space()-round(self.state["scroll"]))
        start, end = (left + 4, left + panel - 4)
        length = sum((len(name) + 5 for name in self.categories)) - 1
        return (left, left + panel, y, start, end, max(0, length - max(1, end - start)))

    def category_padding(self, height):
        return min(6, max(0, (height - 35) // 70))

    def keep_category_visible(self, width, height):
        left, right, y, start, end, maximum = self.categories_geometry(width, height)
        index = self.state["category"]
        pos = sum((len(name) + 5 for name in self.categories[:index]))
        size = len(self.categories[index]) + 4
        target = self.state["cat_target"]
        if pos < target:
            target = pos
        if pos + size > target + end - start:
            target = pos + size - (end - start)
        self.state["cat_target"] = max(0, min(maximum, target))

    def tick_base(self, delta, width, height):
        before = tuple((round(self.state[k], 3) for k in ("scroll", "cat_scroll", "compression")))
        maximum = self.scroll_max(width, height)
        self.state["target_scroll"] = max(0, min(maximum, self.state["target_scroll"]))
        self.state["scroll"] = max(0, min(maximum, self.state["scroll"]))
        amount = 1 - math.exp(-max(0, delta) / 0.085)
        if os.environ.get("TATSUMAKI_REDUCED_MOTION") == "1":
            amount = 1.0
        self.state["scroll"] += (self.state["target_scroll"] - self.state["scroll"]) * amount
        if abs(self.state["target_scroll"] - self.state["scroll"]) < 0.02:
            self.state["scroll"] = self.state["target_scroll"]
        desired = min(1.0, self.state["scroll"] / 8.0)
        self.state["compression"] += (desired - self.state["compression"]) * amount
        if abs(desired - self.state["compression"]) < 0.005:
            self.state["compression"] = desired
        if self.state["jump_category"] is None:
            active = 0
            for section in self.document(width, height)[0]:
                if section["y"] <= self.state["scroll"] + 0.5:
                    active = section["index"]
            if maximum and self.state["scroll"] >= maximum - 0.5:
                active = len(self.categories) - 1
            if active != self.state["category"]:
                self.state["category"] = active
                self.keep_category_visible(width, height)
        elif abs(self.state["target_scroll"] - self.state["scroll"]) < 0.5:
            self.state["jump_category"] = None
        limit = self.categories_geometry(width, height)[5]
        self.state["cat_target"] = max(0, min(limit, self.state["cat_target"]))
        self.state["cat_scroll"] = max(0, min(limit, self.state["cat_scroll"]))
        self.state["cat_scroll"] += (self.state["cat_target"] - self.state["cat_scroll"]) * amount
        if abs(self.state["cat_target"] - self.state["cat_scroll"]) < 0.02:
            self.state["cat_scroll"] = self.state["cat_target"]
        modal = self.state["modal"]
        modal_moving = False
        if modal:
            previous = modal["scroll"]
            modal["scroll"] += (modal["target"] - modal["scroll"]) * amount
            if abs(modal["target"] - modal["scroll"]) < 0.02:
                modal["scroll"] = modal["target"]
            modal_moving = previous != modal["scroll"]
        after = tuple((round(self.state[k], 3) for k in ("scroll", "cat_scroll", "compression")))
        if before != after or modal_moving:
            self.state["version"] += 1

    def picture(self, canvas, pixels, x, y, width, height, clip_top=0, clip_bottom=None, dim=False, solid=False, radius=0):
        bottom = canvas.height if clip_bottom is None else clip_bottom
        for row in range(height):
            if not clip_top <= y + row < bottom:
                continue
            inset = min(width // 4, corner_inset(row, height, radius))
            for col in range(inset, width - inset):
                if pixels:
                    sx = min(39, col * 40 // max(1, width))
                    sy = min(23, (row * 2) * 24 // (height * 2))
                    ey = min(23, (row * 2 + 1) * 24 // (height * 2))
                    top = pixels[sy * 40 + sx]
                    low = pixels[ey * 40 + sx]
                    if dim:
                        factor = 1 - 0.48 * min(1, max(0, float(dim)))
                        top = tuple((round(v * factor) for v in top))
                        low = tuple((round(v * factor) for v in low))
                    if solid:
                        color = tuple((round((a + b) / 2) for a, b in zip(top, low)))
                        canvas.text(x + col, y + row, " ", style(color, color))
                    else:
                        canvas.text(x + col, y + row, "▀", style(top, low))
                else:
                    canvas.text(x + col, y + row, "·" if (row + col) % 5 == 0 else " ", style((55, 55, 55), (23, 23, 23)))

    def cart_lines(self, pid):
        return [item for item in self.state["cart"].values() if item["pid"] == pid]

    def quantity(self, pid):
        return sum((item["quantity"] for item in self.cart_lines(pid)))

    def draw_card(self, canvas, p, x, y, width, clip_top, clip_bottom, metrics=(6, 1, 12)):
        pid = str(p["id"])
        count = self.quantity(pid)
        photo, button, card_height = metrics
        level = canvas.level("product:" + pid, x, y, width, card_height)
        badge = self.state.get("badges", {}).get(pid, {"value": float(bool(count)), "count": count})
        progress = max(0, min(1.2, badge["value"]))
        self.picture(canvas, self.product_pixels(p), x, y, width, photo, clip_top, clip_bottom, min(1, progress),
                     radius=min(photo // 2, width // 8, max(1, photo // 5)))

        def text(row, value, color=Theme.dim, offset=0):
            if clip_top <= row < clip_bottom:
                canvas.text(x + offset, row, value[:max(0, width - offset)], color)
        score = p.get("avg_score")
        if progress > 0.03:
            value = str(badge["count"])
            bw = min(width, len(value) + 4)
            bx = x + max(0, (width - bw) // 2)
            by = y + max(0, (photo - 3) // 2) + round((1 - progress) * 2)
            color = blend((55, 45, 38), (255, 230, 210), min(1, progress))
            canvas.rectangle(bx, by, bw, 3, style(color, (30, 24, 20)))
            canvas.text(bx + 1, by + 1, value.center(max(1, bw - 2)), style((255, 255, 255), (30, 24, 20)))
        for row, line in enumerate(textwrap.wrap(p["name"], max(1, width))[:2]):
            text(y + photo + 1 + row, line, style(blend((195, 195, 195), Theme.accent, level)))
        weight=str(p.get("info",{}).get("weight") or "")
        rating="★ "+format(score,".1f") if score else ""
        if rating:
            text(y+photo+3,weight[:max(0,width-len(rating)-1)],Theme.gray)
            text(y+photo+3,rating,style(Theme.accent),max(0,width-len(rating)))
        else:
            text(y+photo+3,weight,Theme.gray)
        button_top = y + photo + 5
        by = button_top + button // 2
        if button > 1:
            color = (142, 69, 26) if count else blend(
                (54, 43, 35), Theme.accent, canvas.level("buy:" + pid, x, button_top, width, button))
            for row in range(button):
                py = button_top + row
                if py != by and clip_top <= py < clip_bottom:
                    cut = corner_inset(row, button, button // 2)
                    canvas.text(x + cut, py, " " * max(0, width - cut * 2), style(color, color))
        if not clip_top <= by < clip_bottom:
            return
        if count:
            bg = (142, 69, 26)
            canvas.text(x, by, " " * width, style((255, 255, 255), bg))
            minus = canvas.level("minus:" + pid, x, by, 3)
            plus = canvas.level("plus:" + pid, x + width - 3, by, 3)
            canvas.text(x, by, " − ", style((255, 255, 255), blend(bg, Theme.accent, minus)))
            canvas.text(x + width - 3, by, " + ", style((255, 255, 255), blend(bg, Theme.accent, plus)))
            total = sum((v["quantity"] * v["price"] for v in self.cart_lines(pid)))
            canvas.text(x + 3, by, money(total).center(max(0, width - 6)), style((255, 255, 255), bg))
        else:
            hover = canvas.level("buy:" + pid, x, by, width)
            price = p.get("min_price") or p.get("price", 0)
            prefix = "от " if p.get("has_modifiers") and price != p.get("price") else ""
            self.pill(canvas,x,by,width,"+ "+prefix+money(price),blend((220,220,220),(28,19,13),hover),blend((54,43,35),Theme.accent,hover))

    def active_groups(self, p, choices):
        groups = {g["id"]: g for g in p.get("modifier_groups", [])}
        primaries = {m["id"] for m in p.get("available_modifiers", []) if choices.get(str(m["id"]), 0) and (not groups.get(m["group_id"], {}).get("is_complement", True))}
        context = primaries or {p["id"]}
        return [g for g in p.get("modifier_groups", []) if not g.get("condition_product_ids") or context.intersection(g["condition_product_ids"])]

    def open_product(self, pid):
        self.state["target_scroll"] = self.state["scroll"]
        p = self.by_id[pid]
        choices = {}
        for group in p.get("modifier_groups", []):
            mods = [m for m in p.get("available_modifiers", []) if m["group_id"] == group["id"]]
            if not group.get("is_complement") and mods:
                default = next((m for m in mods if m.get("is_default")), mods[0])
                choices[str(default["id"])] = 1
        self.state["modal"] = {"pid": pid, "choices": choices, "comments": [], "quantity": 1, "scroll": 0.0, "target": 0.0, "error": ""}

    def selected_options(self, p, modal):
        groups = {g["id"] for g in self.active_groups(p, modal["choices"])}
        return [(m, modal["choices"].get(str(m["id"]), 0)) for m in p.get("available_modifiers", []) if m["group_id"] in groups and modal["choices"].get(str(m["id"]), 0) > 0]

    def configured_price(self, p, modal):
        groups = {g["id"]: g for g in self.active_groups(p, modal["choices"])}
        selected = self.selected_options(p, modal)
        replacement = [(m, n) for m, n in selected if not groups[m["group_id"]].get("is_complement")]
        price = sum((m.get("price", 0) * n for m, n in replacement)) if replacement else p.get("price", 0)
        return price + sum((m.get("price", 0) * n for m, n in selected if groups[m["group_id"]].get("is_complement") and m.get("consider_price", True)))

    def configured_details(self, p, modal):
        groups = {g["id"]: g for g in self.active_groups(p, modal["choices"])}
        primary = next((m for m, n in self.selected_options(p, modal) if not groups[m["group_id"]].get("is_complement")), None)
        result = dict(p)
        if primary:
            for key in ("description", "consist", "photo"):
                if primary.get(key):
                    result[key] = primary[key]
            result["info"] = {**p.get("info", {}), **primary.get("info", {})}
        return result

    def selection_error(self, p, modal):
        if any((str(p["id"]) == str(v.get("id", v) if isinstance(v, dict) else v) for v in self.data.get("stop_list", []))):
            return "Товар временно недоступен"
        for group in self.active_groups(p, modal["choices"]):
            mods = [m for m in p.get("available_modifiers", []) if m["group_id"] == group["id"]]
            if not mods:
                continue
            chosen = [modal["choices"].get(str(m["id"]), 0) for m in mods]
            total = sum(chosen)
            distinct = sum((n > 0 for n in chosen))
            minimum = max(group.get("min_count", 0), group.get("min_modifiers_count", 0) if not group.get("allow_stacking_identical_dishes") else 0)
            if group.get("is_choice_required") and (not minimum):
                minimum = 1
            maximum = group.get("max_count") or 999
            if total < minimum:
                return group.get("error_text") or f"{group.get("title") or "Вариант"}: выберите минимум {minimum}"
            if total > maximum:
                return f"Можно выбрать максимум {maximum}"
            if not group.get("allow_stacking_identical_dishes") and group.get("max_modifiers_count") and (distinct > group["max_modifiers_count"]):
                return f"Максимум разных вариантов: {group["max_modifiers_count"]}"
        return ""

    def change_modifier(self, mid, remove=False):
        modal = self.state["modal"]
        p = self.by_id[modal["pid"]]
        modifier = next((m for m in p.get("available_modifiers", []) if str(m["id"]) == mid))
        group = next((g for g in self.active_groups(p, modal["choices"]) if g["id"] == modifier["group_id"]))
        choices = modal["choices"]
        count = choices.get(mid, 0)
        members = [m for m in p["available_modifiers"] if m["group_id"] == group["id"]]
        if remove:
            choices[mid] = max(0, count - 1)
        elif not group.get("is_multiple_choice"):
            for m in members:
                choices.pop(str(m["id"]), None)
            choices[mid] = 1
        elif count and (not group.get("allow_stacking_identical_dishes")):
            choices.pop(mid, None)
        else:
            total = sum((choices.get(str(m["id"]), 0) for m in members))
            limit = group.get("max_count") or 999
            max_distinct = group.get("max_modifiers_count") or 999
            distinct = sum((choices.get(str(m["id"]), 0) > 0 for m in members))
            if total >= limit or (not count and distinct >= max_distinct):
                modal["error"] = f"В этой группе можно выбрать максимум {limit}"
                return
            cap = modifier.get("max_number_choose") or 999
            if count >= cap:
                return
            choices[mid] = count + 1
        modal["error"] = ""
        allowed = {m["id"] for g in self.active_groups(p, choices) for m in p.get("available_modifiers", []) if m["group_id"] == g["id"]}
        modal["choices"] = {k: v for k, v in choices.items() if int(k) in allowed and v > 0}

    def add_configured(self):
        modal = self.state["modal"]
        p = self.by_id[modal["pid"]]
        error = self.selection_error(p, modal)
        if error:
            modal["error"] = error
            return
        options = sorted(((str(m["id"]), n) for m, n in self.selected_options(p, modal)))
        comments = sorted(modal["comments"])
        key = modal["pid"] + "|" + json.dumps([options, comments], ensure_ascii=False, separators=(",", ":"))
        if key in self.state["cart"]:
            self.state["cart"][key]["quantity"] += modal["quantity"]
        else:
            self.state["cart"][key] = {"pid": modal["pid"], "name": p["name"], "quantity": modal["quantity"], "price": self.configured_price(p, modal), "options": options, "comments": comments}
        self.state["modal"] = None

    def change_quantity(self, pid, delta):
        lines = [(k, v) for k, v in self.state["cart"].items() if v["pid"] == pid]
        if not lines:
            self.open_product(pid)
            if not self.by_id[pid].get("has_modifiers"):
                self.add_configured()
            return
        if delta > 0 and len(lines) > 1:
            self.open_product(pid)
            return
        key, item = lines[-1]
        item["quantity"] += delta
        if item["quantity"] <= 0:
            del self.state["cart"][key]

    def select_category(self, index, width, height):
        if self.state.get("query"):
            self.state["query"] = ""
            self.state["query_input"] = ""
            self.state["query_age"] = 0.0
        index = max(0, min(len(self.categories) - 1, index))
        self.state["category"] = index
        self.state["jump_category"] = index
        self.state["target_scroll"] = min(self.scroll_max(width, height), self.document(width, height)[0][index]["y"])
        self.keep_category_visible(width, height)

    def set_scrollbar(self, position, width, height):
        top = self.geometry(width, height)[2]
        viewport = self.geometry(width, height)[3]
        maximum = self.scroll_max(width, height)
        total = self.document(width, height)[1]
        thumb = max(1, round(viewport * viewport / total))
        ratio = (position[1] - top - thumb / 2) / max(1, viewport - thumb)
        self.state["target_scroll"] = max(0, min(maximum, ratio * maximum))
        self.state["jump_category"] = None

    def handle_event_base(self, event, width, height):
        kind = event[0]
        if kind == "release":
            self.state["drag"] = None
            return
        if kind == "move":
            if self.state["drag"] == "scrollbar":
                self.set_scrollbar(event[1], width, height)
                self.state["version"] += 1
            return
        if kind == "wheel":
            delta = event[1]
            pos = event[2]
            if self.state["modal"]:
                self.state["modal"]["target"] = max(0, self.state["modal"]["target"] - delta * 3)
            elif abs(pos[1] - self.categories_geometry(width,height)[2]) <= self.category_padding(height):
                self.state["cat_target"] -= delta * 14
            else:
                self.state["target_scroll"] -= delta * max(3, height // 18)
                self.state["jump_category"] = None
            self.state["version"] += 1
            return
        if kind == "key":
            key = event[1]
            if key == 27:
                self.state["modal"] = None
            elif self.state["modal"]:
                if key in (38, 40, 33, 34):
                    self.state["modal"]["target"] = max(0, self.state["modal"]["target"] + (-1 if key in (38, 33) else 1) * (10 if key in (33, 34) else 2))
                if key == 13:
                    self.add_configured()
            elif key in (37, 39):
                self.select_category(self.state["category"] + (-1 if key == 37 else 1), width, height)
            elif key in (38, 40, 33, 34):
                self.state["target_scroll"] += (-1 if key in (38, 33) else 1) * (self.geometry(width, height)[3] - 2 if key in (33, 34) else 3)
                self.state["jump_category"] = None
            elif key == 36:
                self.state["target_scroll"] = 0.0
                self.state["jump_category"] = None
            elif key == 35:
                self.state["target_scroll"] = self.scroll_max(width, height)
                self.state["jump_category"] = None
            self.state["version"] += 1
            return
        if kind != "click":
            return
        target = self.hit_test(width, height, event[1])
        if not target:
            return
        if self.state["modal"]:
            modal = self.state["modal"]
            if target in ("modal:close", "modal:outside"):
                self.state["modal"] = None
            elif target == "modal:plus":
                modal["quantity"] = min(99, modal["quantity"] + 1)
            elif target == "modal:minus":
                modal["quantity"] = max(1, modal["quantity"] - 1)
            elif target == "modal:add":
                self.add_configured()
            elif target.startswith("option:"):
                self.change_modifier(target.split(":")[1])
            elif target.startswith("remove:"):
                self.change_modifier(target.split(":")[1], True)
            elif target.startswith("comment:"):
                cid = int(target.split(":")[1])
                if cid in modal["comments"]:
                    modal["comments"].remove(cid)
                else:
                    modal["comments"].append(cid)
        elif target.startswith("category:"):
            self.select_category(int(target.split(":")[1]), width, height)
        elif target.startswith("categories:"):
            self.state["cat_target"] += (1 if target.endswith("next") else -1) * max(10, self.geometry(width, height)[1] * 0.65)
        elif target == "scrollbar":
            self.state["drag"] = "scrollbar"
            self.set_scrollbar(event[1], width, height)
        elif target.startswith("product:"):
            self.open_product(target.split(":")[1])
        elif target.startswith("buy:"):
            pid = target.split(":")[1]
            self.open_product(pid)
            if not self.by_id[pid].get("has_modifiers"):
                self.add_configured()
        elif target.startswith("plus:"):
            self.change_quantity(target.split(":")[1], 1)
        elif target.startswith("minus:"):
            self.change_quantity(target.split(":")[1], -1)
        elif target == "Главная":
            self.state["target_scroll"] = 0.0
            self.state["jump_category"] = None
        elif target == "Меню":
            self.select_category(0, width, height)
        self.state["version"] += 1

    def account_store(self):
        return AccountStore(self.root / "memory" / "accounts.json")

    def profile(self):
        account=self.state.get("account")
        return self.account_store().read().get(account,{}).get("profile",{}) if account else {}

    def apply_profile(self):
        profile = self.profile()
        if profile:
            for field in ("recipient", "phone", "street", "house", "apartment"):
                self.state[field] = profile.get(field, "")
            if profile.get("city"):
                self.state["city"] = profile["city"]
        self.rebuild_address()

    def address_suggestion(self,field,value):
        candidates=list(self.selected_city().get("sub",[])) if field=="city" else []
        if field in ("street","house"):
            candidates += [self.profile().get(field,"")]
            for _,order in self.records("orders"):
                if order.get("account")==self.state.get("account"):
                    candidates.append(order.get(field,""))
        value=value.strip().casefold()
        return next((c for c in candidates if c and c.casefold().startswith(value) and c.casefold()!=value),"")

    def format_phone(self,value):
        digits="".join(c for c in value if c in "0123456789")
        if not digits:return ""
        if digits[0] in "78":digits=digits[1:]
        digits=digits[:10]
        if not digits:return "+7" if value else ""
        phone="+7 ("+digits[:3]
        if len(digits)>=3:phone+=")"
        if len(digits)>3:phone+=" "+digits[3:6]
        if len(digits)>6:phone+="-"+digits[6:8]
        if len(digits)>8:phone+="-"+digits[8:10]
        return phone

    def is_admin(self):
        return self.state.get("account")=="admin@saydef.ru"

    def records(self,group):
        folder=self.root/"memory"/group
        records=[]
        paths=list(folder.glob("*.json"))
        if group=="orders":paths+=list((self.root/"orders").glob("*.json"))
        for path in sorted(paths,key=lambda p:p.stat().st_mtime,reverse=True):
            try:record=json.loads(path.read_text(encoding="utf-8"))
            except (OSError,ValueError):continue
            if self.is_admin() or self.owns_record(record):
                records.append((path,record))
        return records

    def write_record(self,path,value):
        self.active_order_cache=(None,None)
        path.parent.mkdir(parents=True,exist_ok=True)
        temporary=path.with_suffix(".tmp")
        temporary.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding="utf-8")
        temporary.replace(path)

    def account_controls(self,x,y,w,h):
        page=self.state.get("account_page","home")
        items=[]
        def add(key,label,row):
            items.append(("panel:"+key,label,x+2,y+row,w-4))
        if page=="home":
            labels=[("profile","Мой профиль"),("orders","Мои заказы"),("tickets","Поддержка")]
            if self.is_admin():
                labels.extend((("admin-orders","Все заказы"),("users","Пользователи"),("admin-tickets","Все обращения")))
            size=(w-8)//3
            card_height=self.home_card_height(h)
            for index,(key,label) in enumerate(labels):
                items.append(("panel:"+key,label,x+2+(index%3)*(size+2),y+6+(index//3)*(card_height+1),size))
            exit_width=min(w-4,23)
            items.append(("panel:logout","Выйти из аккаунта",x+w-exit_width-2,y+h-3,exit_width))
            return items
        add("list-back" if page=="detail" else "home","‹  Назад",2)
        if page in ("profile","edit-user","edit-order"):
            fields=self.panel_fields(page)
            visible=max(1,(h-8)//2)
            offset=min(self.state.get("account_offset",0),max(0,len(fields)-visible))
            for index,(key,title) in enumerate(fields[offset:offset+visible]):
                if page=="edit-order" and key=="status":
                    status=self.state["profile_edit"].get("status","active")
                    add("cycle-status","Статус · "+self.order_status_label(status)+"   ›",4+index*2)
                else:add("input:"+key,title,4+index*2)
            add("save-profile" if page=="profile" else "save-edit","Сохранить",h-3)
        elif page in ("orders","admin-orders","tickets","admin-tickets","users"):
            if page=="tickets":add("new-ticket","＋ Создать обращение",3)
            rows=self.panel_rows(page)
            offset=self.card_offset(rows,h)
            for i,(key,label,subtitle) in enumerate(rows[offset:offset+self.account_card_count(h)]):
                add("detail:"+key,label,6+i*5)
        elif page=="detail":
            if self.state.get("account_group")=="orders":
                order=self.state["account_record"]
                live=order.get("status","active") in ("active","preparing","ready")
                actions=[]
                if self.state.get("confirm_cancel") and live:
                    actions=[("keep-order","Оставить заказ"),("confirm-cancel","Подтвердить отмену")]
                else:
                    if self.is_admin():actions.append(("edit","Редактировать"))
                    if live and self.is_admin():actions.append(("complete","Завершить"))
                    if live:actions.append(("cancel","Отменить заказ"))
                if actions:
                    cols=min(len(actions),3 if w>=64 else 2)
                    size=(w-4-(cols-1)*2)//cols
                    start=h-3-(len(actions)-1)//cols*2
                    for i,(key,label) in enumerate(actions):
                        items.append(("panel:"+key,label,x+2+(i%cols)*(size+2),y+start+(i//cols)*2,size))
                return items
            if self.is_admin() and self.state.get("account_group") in ("orders","users"):
                add("edit","Редактировать",h-5)
                if self.state.get("account_group")=="users" and self.state.get("account_user_key")!="admin@saydef.ru":
                    add("toggle-ban","Разблокировать" if self.state["account_record"].get("banned") else "Заблокировать",h-3)
            if self.state.get("account_group")=="orders" and self.state["account_record"].get("status","active")=="active":
                if self.state.get("confirm_cancel"):
                    add("keep-order","Оставить заказ",h-4)
                    add("confirm-cancel","Подтвердить отмену",h-3)
                else:
                    add("cancel","Отменить заказ",h-3)
            elif self.state.get("account_group")=="tickets" and self.state["account_record"].get("status")=="closed" and self.is_admin():
                add("reopen-ticket","Открыть обращение снова",h-3)
            elif self.state.get("account_group")=="tickets" and self.state["account_record"].get("status")!="closed":
                add("input:message","Сообщение: "+self.state.get("account_text",""),h-5)
                add("reply","Отправить сообщение",h-4)
                if self.is_admin():add("close-ticket","Закрыть тикет",h-3)
            if self.state.get("account_group")=="orders" and self.is_admin() and self.state["account_record"].get("status","active")=="active":
                add("complete","Завершить заказ",h-4)
        elif page=="new-ticket":
            add("input:subject","Тема: "+self.state.get("ticket_subject",""),4)
            add("input:message","Сообщение: "+self.state.get("account_text",""),6)
            add("send","Создать обращение",h-3)
        return items

    def panel_fields(self,page):
        if page=="profile":return [("recipient","Имя"),("phone","Телефон"),("current","Текущий пароль"),("password","Новый пароль")]
        if page=="edit-user":return [("recipient","Имя"),("phone","Телефон"),("password","Новый пароль"),("city","Город"),("street","Улица"),("house","Дом"),("apartment","Квартира")]
        return [("status","Статус: active / preparing / ready / completed / cancelled"),("recipient","Получатель"),("phone","Телефон"),("city","Город"),("street","Улица"),("house","Дом"),("apartment","Квартира"),("address","Адрес заказа"),("delivery","Способ: delivery / pickup"),("department","Пункт выдачи")] + [(f"qty{i}",item["name"]+" · количество") for i,item in enumerate(self.state["account_record"]["items"])]

    def order_status_label(self,status):
        return {"active":"Принят","preparing":"Готовится","ready":"Готов","completed":"Завершён","cancelled":"Отменён","open":"Открыт","closed":"Закрыт"}.get(status,status)

    def panel_rows(self,page):
        if page=="users":
            return [(key,user.get("profile",{}).get("recipient") or key,key) for key,user in self.account_store().read().items()]
        group="tickets" if "tickets" in page else "orders"
        result=[]
        for i,(_,record) in enumerate(self.records(group)):
            if page in ("orders","tickets") and not self.owns_record(record):continue
            status=self.order_status_label(record.get("status","active"))
            if group=="orders":
                result.append((str(i),f"Заказ №{record["id"]}  ·  {money(record.get("total",0))}",status+"  ·  "+", ".join(item["name"] for item in record.get("items",[]))))
            else:
                result.append((str(i),record["subject"],status+"  ·  "+str(len(record["messages"]))+" сообщений"))
        return result

    def owns_record(self,record):
        account=self.state.get("account")
        if not account:return False
        return record.get("account")==account or record.get("account") in self.account_store().read().get(account,{}).get("previous_emails",[])

    def save_panel_edit(self, page):
        state=self.state
        data=state["profile_edit"]
        if data.get("phone") and len(re.sub(r"\D","",data["phone"]))!=11:
            raise ValueError("Введите полный номер телефона")
        if page=="edit-order":
            record=dict(state["account_record"])
            updates={key:data[key] for key,_ in self.panel_fields(page) if key in data and not key.startswith("qty")}
            updates["status"]=updates.get("status","active").strip().lower()
            if updates["status"] not in ("active","preparing","ready","completed","cancelled"):
                raise ValueError("Укажите статус из списка")
            if updates.get("delivery") not in ("delivery","pickup"):
                raise ValueError("Выберите delivery или pickup")
            if updates.get("department"):
                updates["department"]=int(updates["department"])
            items=[]
            for i,item in enumerate(record["items"]):
                amount=int(data.get(f"qty{i}",item["quantity"]))
                if not 0<=amount<=999:raise ValueError("Количество должно быть от 0 до 999")
                if amount:items.append(dict(item,quantity=amount))
            if not items:raise ValueError("В заказе должна остаться хотя бы одна позиция")
            record.update(updates,items=items,total=sum(i["price"]*i["quantity"] for i in items))
            self.write_record(state["account_path"],record)
            state.update(account_record=record,account_page="detail",account_offset=0)
            return
        current=state["account"] if page=="profile" else state["account_user_key"]
        store=self.account_store();users=store.read();user=users[current]
        password=data.get("password","")
        if page=="profile" and password:
            store.login(current,data.get("current",""))
        if password:
            if len(password)<8:raise ValueError("Новый пароль должен содержать минимум 8 символов")
            updated=store.record(current,password,user.get("role","customer"))
            user.update(salt=updated["salt"],digest=updated["digest"])
        profile=user.setdefault("profile",{})
        profile.update({key:data[key] for key in ("recipient","phone","city","street","house","apartment") if key in data})
        store.write(users)
        if page=="profile":
            state["account_page"]="home"
            self.apply_profile()
        else:state.update(account_record=user,account_page="detail")
        state["profile_edit"]={}
        state["account_focus"]=None

    def account_card_count(self,height):
        return max(1,(height-8)//5)

    def card_offset(self,rows,height):
        return min(self.state.get("account_offset",0),max(0,len(rows)-self.account_card_count(height)))

    def service_card_radius(self,height):
        return max(3,(height-5)//2)

    def account_details(self,canvas,x,y,w,h):
        page=self.state.get("account_page")
        if page in ("home","profile") and self.state.get("account"):
            profile=self.profile()
            if page=="home":
                canvas.rectangle(x+2,y+2,w-4,4,style((104,100,95),(34,33,32)))
                caption=profile.get("recipient") or ("Администратор" if self.is_admin() else "Ваш профиль")
                canvas.text(x+4,y+3,caption[:w-8],style(Theme.white if isinstance(Theme.white,tuple) else (246,244,241),(34,33,32)))
                canvas.text(x+4,y+4,(profile.get("phone") or "Добавьте имя и телефон в профиле")[:w-8],style((200,195,189),(34,33,32)))
            return
        if page in ("orders","admin-orders","tickets","admin-tickets","users"):
            rows=self.panel_rows(page)
            offset=self.card_offset(rows,h)
            if not rows:canvas.text(x+3,y+5,"Пока ничего нет",Theme.gray)
            for index,(key,label,subtitle) in enumerate(rows[offset:offset+self.account_card_count(h)]):
                row=y+6+5*index
                hover=canvas.level("panel:detail:"+key,x+2,row-1,w-4,4)
                fill=blend((34,33,32),(53,49,47),hover)
                canvas.rectangle(x+2,row-1,w-4,4,style((106,96,92),fill))
                icon="▤" if "orders" in page else "✉" if "tickets" in page else "◎"
                canvas.text(x+4,row,icon,style(Theme.accent,fill))
                canvas.text(x+7,row,label[:w-13],style((255,235,215),fill))
                canvas.text(x+4,row+1,subtitle[:w-10],style((220,210,205),fill))
                canvas.text(x+w-4,row,"›",style(Theme.accent,fill))
            return
        if page!="detail":return
        record=self.state["account_record"]
        lines=[]
        if "messages" in record:
            lines=[record["subject"],"Статус: "+self.order_status_label(record["status"])]
            for msg in record["messages"]:
                lines.extend(textwrap.wrap(msg["author"]+": "+msg["text"],max(8,w-5)))
        elif "items" in record:
            self.draw_order_detail(canvas,x,y,w,h,record)
            return
        else:
            labels={"recipient":"Имя","phone":"Телефон","city":"Город","street":"Улица","house":"Дом","apartment":"Квартира"}
            lines=[record["name"], "Роль: "+record.get("role","customer")]
            lines += [labels.get(k,k)+": "+str(v) for k,v in record.get("profile",{}).items() if v]
        visible=max(1,h-10)
        start=min(self.state.get("account_offset",0),max(0,len(lines)-visible))
        for i,line in enumerate(lines[start:start+visible]):
            bg=(35,32,29) if start+i<2 else ((27,26,25) if i%2 else (31,29,27))
            fg=Theme.accent if start+i==1 else (235,229,223)
            canvas.text(x+2,y+4+i,(" "+line[:w-6]).ljust(w-4),style(fg,bg))

    def draw_order_detail(self,canvas,x,y,width,height,record):
        size=width-4
        status=self.order_status_label(record.get("status","active"))
        total=money(record.get("total",0))
        bg=(37,31,26)
        canvas.rectangle(x+2,y+4,size,4,style((130,95,67),bg))
        interior=size-2
        number="№ "+str(record["id"])
        canvas.text(x+3,y+5,(" "+number)[:interior].ljust(interior),style((248,230,212),bg))
        canvas.text(x+3,y+6,(" "+status)[:max(1,interior-len(total)-2)],style(Theme.accent,bg))
        canvas.text(x+2+size-1-len(total),y+6,total,style((255,235,215),bg))
        pickup=record.get("delivery")=="pickup"
        address=record.get("address","")
        if pickup:
            address=next((d["address"] for city in self.locations["cities"] for d in city["departments"]
                          if str(d["id"])==str(record.get("department"))),"")
        lines=[("Самовывоз" if pickup else "Доставка", True)]
        for field in ("city","recipient","phone"):
            if record.get(field):lines.append((str(record[field]),False))
        if address:lines.extend((part,False) for part in textwrap.wrap(address,size-2))
        lines.append(("Состав заказа",True))
        for item in record.get("items",[]):
            qty=item["quantity"]
            lines.append((f"{qty} × {item["name"]}  ·  {money(item["price"]*qty)}",False))
        bottom=min((py for name,_,_,py,_ in self.account_controls(x,y,width,height) if name!="panel:list-back"),default=y+height-2)-1
        visible=max(1,bottom-(y+8))
        offset=min(self.state.get("account_offset",0),max(0,len(lines)-visible))
        for index,(line,heading) in enumerate(lines[offset:offset+visible]):
            fill=(46,36,29) if heading else ((27,26,25) if index%2 else (31,29,27))
            color=Theme.accent if heading else (230,223,215)
            canvas.text(x+2,y+8+index,(" "+line[:size-2]).ljust(size),style(color,fill))

    def account_event(self,event,width,height):
        kind=event[0]
        if kind=="key" and event[1] in (33,34):kind="wheel";event=("wheel",1 if event[1]==33 else -1)
        if kind=="wheel":
            page=self.state.get("account_page","home")
            limit=0
            if page=="users":limit=len(self.account_store().read())
            elif page in ("orders","admin-orders","tickets","admin-tickets"):limit=len(self.records("tickets" if "tickets" in page else "orders"))
            elif page=="detail":limit=100
            elif page in ("profile","edit-user","edit-order"):limit=len(self.panel_fields(page))
            self.state["account_offset"]=max(0,min(max(0,limit-1),self.state.get("account_offset",0)-event[1]))
            return True
        field=self.state.get("account_focus")
        if kind=="text" or (kind=="key" and event[1]==8):
            if not field:return True
            if self.state.get("account_page") in ("profile","edit-user","edit-order"):
                data=self.state["profile_edit"];key=field
            else:
                data=self.state;key="ticket_subject" if field=="subject" else "account_text"
            value=data.get(key,"")
            if kind=="text":value+=event[1]
            elif field=="phone":value="".join(c for c in value if c.isdigit())[:-1]
            else:value=value[:-1]
            data[key]=self.format_phone(value) if field=="phone" else value[:500]
            if field in ("city","street","house"):
                self.state["account_message"]="↓ Подставить: "+self.address_suggestion(field,data[key]) if self.address_suggestion(field,data[key]) else ""
            return True
        if kind=="key" and event[1]==40 and self.state.get("account_page")=="profile" and field in ("city","street","house"):
            profile=self.state["profile_edit"]
            suggestion=self.address_suggestion(field,profile.get(field,""))
            if suggestion:profile[field]=suggestion
            self.state["account_message"]=""
            return True
        if kind=="key" and event[1]==9 and self.state.get("account_page") in ("profile","edit-user","edit-order"):
            fields=tuple(k for k,_ in self.panel_fields(self.state["account_page"]))
            self.state["account_focus"]=fields[(fields.index(field)+1)%len(fields)] if field in fields else fields[0]
            self.state["account_offset"]=max(0,fields.index(self.state["account_focus"])-max(1,(self.dialog_bounds(width,height)[3]-8)//2)+1)
            return True
        if kind!="click":return False
        target=self.hit_test(width,height,event[1])
        if not target or not target.startswith("panel:"):return False
        action=target[6:]
        state=self.state
        account=state["account"]
        if action in ("admin-orders","admin-tickets","users","complete","close-ticket","reopen-ticket") and not self.is_admin():return True
        if action in ("home","profile","orders","tickets","admin-orders","admin-tickets","users","new-ticket"):
            state.update(account_page=action,account_offset=0,account_focus=None,account_message="")
            if action=="profile":state.update(profile_edit=dict(self.profile()),account_focus="recipient")
            if action=="new-ticket":state.update(ticket_subject="",account_text="",account_focus="subject")
        elif action=="list-back":
            state.update(account_page=state.get("account_list","home"),account_offset=0,account_focus=None)
        elif action=="logout":
            state.update(account=None,dialog=None,account_focus=None,recipient="",phone="",address="",street="",house="",apartment="")
        elif action.startswith("input:"):
            state["account_focus"]=action.split(":",1)[1]
        elif action in ("save-profile","save-edit"):
            if action=="save-edit" and not self.is_admin():return True
            try:
                self.save_panel_edit(state["account_page"])
                state["account_message"]="Изменения сохранены"
            except (ValueError,OSError) as exc:state["account_message"]=str(exc)
        elif action=="toggle-ban" and self.is_admin() and state.get("account_group")=="users":
            target=state.get("account_user_key")
            if target and target!="admin@saydef.ru":
                store=self.account_store()
                users=store.read()
                if target in users:
                    row=users[target]
                    row["banned"]=not row.get("banned",False)
                    store.write(users)
                    state.update(account_record=row,account_message="Аккаунт заблокирован" if row["banned"] else "Аккаунт разблокирован")
        elif action=="cycle-status" and self.is_admin() and state["account_page"]=="edit-order":
            statuses=("active","preparing","ready","completed","cancelled")
            current=state["profile_edit"].get("status","active")
            state["profile_edit"]["status"]=statuses[(statuses.index(current)+1)%len(statuses)] if current in statuses else statuses[0]
        elif action=="edit" and self.is_admin():
            record=state["account_record"]
            if state["account_group"]=="users":
                state.update(account_page="edit-user",profile_edit=dict(record.get("profile",{})))
            elif state["account_group"]=="orders":
                state.update(account_page="edit-order",profile_edit={key:str(record.get(key,"")) for key,_ in self.panel_fields("edit-order")})
                state["profile_edit"].update({f"qty{i}":str(item["quantity"]) for i,item in enumerate(record["items"])})
                state["profile_edit"]["status"]=record.get("status","active")
            state.update(account_offset=0,account_focus=None,account_message="")
        elif action in ("prev","next"):
            limit=len(self.account_store().read()) if state["account_page"]=="users" else len(self.records("tickets" if "tickets" in state["account_page"] else "orders"))
            state["account_offset"]=max(0,min(max(0,limit-1),state["account_offset"]+(1 if action=="next" else -1)))
        elif action.startswith("detail:"):
            key=action.split(":",1)[1];page=state["account_page"]
            group="users" if page=="users" else ("tickets" if "tickets" in page else "orders")
            if group=="users":
                if not self.is_admin():return True
                path,record=None,self.account_store().read()[key]
                state["account_user_key"]=key
            else:path,record=self.records(group)[int(key)]
            state.update(account_page="detail",account_list=page,confirm_cancel=False,account_group=group,account_path=path,account_record=record,account_offset=0,account_message="",account_text="",account_focus=None)
        elif action=="send":
            if not state.get("ticket_subject","").strip() or not state.get("account_text","").strip():
                state["account_message"]="Заполните тему и сообщение"
                return True
            ident=uuid.uuid4().hex[:8]
            record=dict(id=ident,account=account,status="open",subject=state["ticket_subject"],messages=[dict(author=account,text=state["account_text"])])
            self.write_record(self.root/"memory"/"tickets"/(ident+".json"),record)
            state.update(account_page="tickets",account_message="Тикет создан",account_focus=None,account_offset=0)
        elif action in ("cancel","keep-order"):
            state["confirm_cancel"]=action=="cancel"
            state["account_message"]="Отмена изменит статус заказа" if state["confirm_cancel"] else ""
        elif action in ("confirm-cancel","complete","reply","close-ticket","reopen-ticket"):
            record=state["account_record"];path=state["account_path"]
            if not self.owns_record(record) and not self.is_admin():return True
            if action=="confirm-cancel":
                if not state.get("confirm_cancel") or record.get("status","active") not in ("active","preparing","ready"):return True
                record["status"]="cancelled"
                state.update(confirm_cancel=False,account_message="Заказ отменён")
            elif action=="complete":
                if record.get("status","active") not in ("active","preparing","ready"):return True
                record["status"]="completed"
                state["account_message"]="Заказ завершён"
            elif action=="close-ticket":record["status"]="closed"
            elif action=="reopen-ticket":record["status"]="open"
            elif state.get("account_text","").strip():
                record["messages"].append(dict(author="Поддержка" if self.is_admin() else account,text=state["account_text"]))
                state["account_text"]=""
            self.write_record(path,record)
        return True

    def open_account(self):
        self.state.update(account_page="home",account_offset=0,account_focus=None,account_message="")
        self.state.update(dialog="login", auth_mode="login", auth_name="", auth_password="", auth_focus="name", auth_error="", auth_confirm="")

    def submit_account(self):
        store = AccountStore(self.root / "memory" / "accounts.json")
        try:
            if self.state["auth_mode"] == "register":
                if self.state["auth_password"] != self.state["auth_confirm"]:
                    self.state.update(auth_error="Пароли не совпадают", auth_focus="confirm")
                    return
                name = store.register(self.state["auth_name"], self.state["auth_password"])
            else:
                name = store.login(self.state["auth_name"], self.state["auth_password"])
        except (ValueError, OSError) as error:
            self.state["auth_error"] = str(error) if isinstance(error, ValueError) else "Не удалось открыть хранилище аккаунтов"
            return
        self.state.update(account=name, dialog="login", auth_password="", auth_error="", auth_confirm="", account_page="home", account_offset=0)
        if self.state.pop("support_after_login",False):self.state["account_page"]="tickets"
        self.apply_profile()

    def active_order(self):
        account=self.state.get("account")
        if not account or self.state.get("query"):
            return None
        clock=int(self.state.get("clock",0))
        key=(account,clock)
        cached=getattr(self,"active_order_cache",(None,None))
        if cached[0]!=key:
            order=next(((path,record) for path,record in self.records("orders")
                        if self.owns_record(record) and record.get("status","active") in ("active","preparing","ready")),None)
            self.active_order_cache=(key,order)
        return self.active_order_cache[1]

    def active_order_space(self):
        return 5 if self.active_order() else 0

    def draw_active_order(self,canvas):
        entry=self.active_order()
        if not entry:return
        _,order=entry
        x,w,top,_=self.geometry(canvas.width,canvas.height)
        row=top-round(self.state["scroll"])
        bg=(37,31,26)
        edge=(138,93,61)
        title="Активный заказ"
        number=str(order["id"])
        status=self.order_status_label(order.get("status","active"))
        details=f"""№ {number}  ·  {status}  ·  {money(order.get("total",0))}"""
        if top<=row<canvas.height-1:canvas.text(x,row,"╭"+"─"*(w-2)+"╮",style(edge,bg))
        for dy,label in ((1,title+"  ›"),(2,details)):
            if top<=row+dy<canvas.height-1:
                canvas.text(x,row+dy,"│"+("  "+label)[:w-2].ljust(w-2)+"│",style((244,215,192),bg))
        if top<=row+3<canvas.height-1:canvas.text(x,row+3,"╰"+"─"*(w-2)+"╯",style(edge,bg))

    def banner_height(self, width, height):
        if self.full_width:
            return max(10, min(height // 4, width // 5))
        return max(10, min(42, height // 7, width // 7))

    def catalog_card_metrics(self, height):
        photo = max(6, min(76, height // 7))
        button = min(15, 1 + 2 * max(0, (height - 35) // 65))
        return photo, button, photo + 5 + button

    def document(self, width, height=24):
        return self.build_document(self.panel_width(width), (width - self.panel_width(width)) // 2, self.state["query"],
                                   self.banner_height(width,height)+self.active_order_space()+self.category_padding(height)*2 if self.banners else -2,
                                   self.catalog_card_metrics(height)[2] + max(2, height // 55), self.full_width)

    @lru_cache(maxsize=24)
    def build_document(self, panel, left, query, banner_height, stride, full_width):
        gap = max(2, panel // 95)
        cols = max(1, min(6, (panel + gap) // max(30, stride * 3)))
        size = max(1, (panel - gap * (cols - 1)) // cols)
        size = min(34, size) if stride <= 14 and not full_width else size
        extra = panel - (size * cols + gap * (cols - 1)) if full_width else 0
        sizes = [size + (index < extra) for index in range(cols)]
        starts = [left + index * gap + sum(sizes[:index]) for index in range(cols)]
        if query:
            products = [p for p in self.products if matches(p, query)]
            cards = [(p, starts[n % cols], 2 + n // cols * stride, sizes[n % cols]) for n, p in enumerate(products)]
            title = f"Результаты: {len(products)}" if products else "Ничего не найдено · попробуйте другой запрос"
            return ([{"index": 0, "y": 0, "height": 3 + math.ceil(len(products) / cols) * stride, "cards": cards, "title": title}], max(3, 3 + math.ceil(len(products) / cols) * stride), cols)
        sections = []
        cursor = banner_height+5 if banner_height>=0 else 0
        for index, category in enumerate(self.category_data):
            products = [p for p in self.products if category["id"] in p.get("categories_ids", [])]
            cards = [(p, starts[n % cols], cursor + 2 + n // cols * stride, sizes[n % cols]) for n, p in enumerate(products)]
            height = 3 + math.ceil(len(products) / cols) * stride
            sections.append({"index": index, "y": cursor, "height": height, "cards": cards, "title": self.categories[index]})
            cursor += height
        return (sections, max(1, cursor - 1), cols)
    def recommendations(self):
        present = {item["pid"] for item in self.state["cart"].values()}
        context = sorted(present.intersection(self.model_index))
        model = self.model
        indices = [self.model_index[key] for key in context]
        hidden = [sum(model["inputs"][i][h] for i in indices) / len(indices)
                  for h in range(model["hidden"])] if indices else []
        if not context:
            return []
        hidden = [1/(1+math.exp(-max(-30,min(30,v)))) for v in hidden]
        scores = []
        for key in model["ids"]:
            if key in present or key not in self.by_id:
                continue
            index = self.model_index[key]
            score = sum(a*b for a,b in zip(hidden,model["outputs"][index]))+model["bias"][index]
            scores.append((score,key))
        return [self.by_id[key] for _,key in sorted(scores,reverse=True)[:12]]

    def pill(self,canvas,x,y,width,label,fg,bg,surface=(16,16,16),align_left=False):
        if width<4:
            canvas.text(x,y,label[:width],style(fg,bg))
            return
        inner=width-2
        value=label[:inner]
        canvas.text(x,y,"◖",style(bg,surface))
        canvas.text(x+1,y,value.ljust(inner) if align_left else value.center(inner),style(fg,bg))
        canvas.text(x+width-1,y,"◗",style(bg,surface))

    def control(self, canvas, name, label, x, y, width=None, selected=False, padding=0):
        width = width or len(label) + 2
        level = canvas.level(name, x, y, width)
        bg = blend((124, 61, 25) if selected else (29, 29, 29), (95, 53, 27), level)
        fg = blend((255,235,215) if selected else (205, 205, 205), Theme.accent, level)
        for row in range(-padding, padding + 1):
            if row:
                cut = min(width // 4, corner_inset(row + padding, padding * 2 + 1, padding))
                canvas.text(x + cut, y + row, " " * (width - cut * 2), style(fg, bg))
        canvas.text(x, y, label[:width].center(width), style(fg, bg))
        return (name, x, y, width)

    def selected_city(self):
        return self.locations["cities"][0]

    def selected_department(self):
        return next((d for d in self.selected_city()["departments"] if d["id"] == self.state["department"]), self.selected_city()["departments"][0])

    def dialog_bounds(self, width, height):
        w = min(78, max(16, width - 4))
        kind=self.state["dialog"]
        expanded=kind=="service" or (kind=="login" and self.state.get("account"))
        if expanded:w=min(112,width-4)
        h = min(44 if expanded else 25, max(10, height - (4 if expanded else 2)))
        rise=round((1-self.state.get("service_progress",0))*3) if self.state["dialog"]=="service" else 0
        return ((width - w) // 2, min(height-h,(height-h)//2+rise), w, h)

    def dim_backdrop(self, canvas):
        for row in range(canvas.height):
            for col in range(canvas.width):
                if canvas.rows[row][col] in ("▀", "▄"):
                    match = re.search("48;2;(\\d+);(\\d+);(\\d+)", canvas.colors[row][col])
                    color = tuple((round(int(v) * 0.18) for v in match.groups())) if match else (12, 12, 12)
                    canvas.rows[row][col] = " "
                    canvas.colors[row][col] = style(color, color)
                else:
                    canvas.colors[row][col] = style((55, 55, 55), (12, 12, 12))

    def dialog_controls(self, width, height):
        x, y, w, h = self.dialog_bounds(width, height)
        kind = self.state["dialog"]
        items = []
        if kind == "service":
            size = (w - 7) // 2
            row = y + h // 2
            items = [("support", "Поддержка", x+2,row,size),
                     ("github", "GitHub", x+5+size,row,size)]
        elif kind == "support":
            items = [("support:open", "Открыть поддержку ВКонтакте", x + 2, y + h - 3, w - 4)]
        elif kind == "login":
            if self.state.get("account"):
                items = self.account_controls(x,y,w,h)
            else:
                register = self.state["auth_mode"] == "register"
                items = [("auth:name", "Электронная почта", x+2,y+3,w-4),
                         ("auth:password", "Пароль", x+2,y+5,w-4)]
                if register:
                    items.append(("auth:confirm","Повторите пароль",x+2,y+7,w-4))
                items += [("auth:submit","Создать аккаунт" if register else "Войти",x+2,y+h-5,w-4),
                          ("auth:toggle","Уже есть аккаунт? Войти" if register else "Нет аккаунта? Зарегистрироваться",x+2,y+h-3,w-4)]
        elif kind == "location":
            if self.state.get("location_step",0)==0:
                size=(w-7)//2
                items=[("city","Город   "+self.state["city"]+"   ›",x+2,y+4,w-4),
                       ("delivery","Доставка",x+2,y+8,size),
                       ("pickup","Самовывоз",x+5+size,y+8,size),
                       ("location:save","Продолжить ›",x+2,y+h-2,w-4)]
            else:
                items=[("location:back","‹ Способ получения",x+2,y+3,w-4)]
                half=(w-5)//2
                if self.state["delivery"]=="delivery":
                    items += [("field:street","Улица",x+2,y+6,w-4),
                              ("field:house","Дом",x+2,y+8,half),
                              ("field:apartment","Квартира",x+3+half,y+8,half)]
                else:
                    for index,department in enumerate(self.selected_city()["departments"][:3]):
                        items.append(("department:"+str(department["id"]),department["address"],x+2,y+5+index,w-4))
                if not (self.state["checkout"] and self.profile().get("phone")):
                    items.append(("field:phone","Телефон",x+2,y+10,w-4))
                if self.state["checkout"]:
                    items.append(("field:recipient","Имя",x+2,y+12,w-4))
                items.append(("location:save","Проверить заказ ›" if self.state["checkout"] else "Сохранить выбор",x+2,y+h-2,w-4))
        elif kind == "city":
            for index, name in enumerate(self.selected_city().get("sub", [self.selected_city()["name"]])[:max(1, h - 6)]):
                items.append(("city:" + str(index), name, x + 2, y + 3 + index, w - 4))
        if kind=="receipt" and self.state.get("account") and not self.state.get("receipt_profile_saved"):
            items.append(("receipt:profile","Сохранить данные в профиль",x+2,y+h-3,w-4))
        if kind == "receipt":
            items.append(("dialog:close","Готово",x+2,y+h-2,w-4))
        if kind == "review":
            items += [("checkout:confirm","Оформить заказ",x+2,y+h-4,w-4),("checkout:back","Изменить данные",x+2,y+h-2,w-4)]
        items.append(("dialog:close", "×", x + w - 5, y + 1, 3))
        return items

    def draw_checkout_summary(self,canvas,x,y,w,h,kind):
        review=kind=="review"
        order=self.state if review else self.state.get("receipt",{})
        items=list(self.state["cart"].values()) if review else order.get("items",[])
        total=self.cart_total() if review else order.get("total",0)
        size=w-4
        fill=(47,34,25)
        canvas.rectangle(x+2,y+3,size,4,style((153,101,63),fill))
        title="Итого к оформлению" if review else "✓  Заказ №"+str(self.state["order_id"])
        canvas.text(x+4,y+4,title[:size-4],style((255,235,216),fill))
        canvas.text(x+4,y+5,money(total),style(Theme.accent,fill))
        start=y+8
        end=y+h-(6 if review else 4)
        lines=[]
        if review:
            delivery=order["delivery"]=="delivery"
            address=order["address"] if delivery else self.selected_department()["address"]
            lines=[("Доставка" if delivery else "Самовывоз")+" · "+order["city"],
                   address,order["recipient"]+" · "+order["phone"]]
        lines.extend(f"{item["quantity"]} × {item["name"]}" for item in items)
        limit=max(1,end-start)
        if len(lines)>limit:
            lines=lines[:limit-1]+[f"Ещё строк: {len(lines)-limit+1}"]
        for index,line in enumerate(lines):
            bg=(32,29,27) if index%2==0 else (27,26,25)
            canvas.text(x+2,start+index,("  "+line[:size-3]).ljust(size),style((229,222,215),bg))
        error=self.state.get("form_error") if review else self.state.get("receipt_profile_error")
        if not review and self.state.get("receipt_profile_saved") and not error:
            error="Данные добавлены в профиль"
        if error:canvas.text(x+2,end,error[:size],style(Theme.accent))

    def draw_dialog(self, canvas):
        kind = self.state["dialog"]
        x, y, w, h = self.dialog_bounds(canvas.width, canvas.height)
        self.dim_backdrop(canvas)
        canvas.rectangle(x, y, w, h, style((95, 95, 95), (22, 22, 22)))
        titles = {"review":"Оформление заказа","receipt":"Заказ оформлен","service": "Tatsumaki", "support": "Поддержка", "login": "Войти в аккаунт", "location": "Как получить заказ?", "city": "Город и населённый пункт"}
        title=titles.get(kind,kind)
        if kind=="login":
            if self.state.get("account"):
                title={"home":"Личный кабинет","profile":"Настройки профиля","orders":"Мои заказы","admin-orders":"Все заказы","tickets":"Мои обращения","admin-tickets":"Все обращения","users":"Пользователи","detail":"Подробности","edit-user":"Редактирование пользователя","edit-order":"Редактирование заказа","new-ticket":"Новое обращение"}.get(self.state.get("account_page"),"Личный кабинет")
            else:title="Создать аккаунт" if self.state.get("auth_mode")=="register" else "Вход в Tatsumaki"
        canvas.text(x + 2, y + 1, title[:w - 8], Theme.white)
        if kind in ("review","receipt"):
            self.draw_checkout_summary(canvas,x,y,w,h,kind)
        elif kind == "support":
            city = self.selected_city()
            canvas.text(x + 2, y + 4, "Телефон: " + ", ".join(city.get("phonesMobile", [])), Theme.dim)
            canvas.text(x + 2, y + 10, "Часы работы: " + city.get("workTimeText", ""), Theme.gray)
        elif kind == "login":
            self.account_details(canvas,x,y,w,h)
            message = self.state.get("account_message","") if self.state.get("account") else self.state["auth_error"]
            canvas.text(x + 2, y + h - 2, message[:w - 4], style(Theme.accent))
        elif kind == "location":
            first=self.state.get("location_step",0)==0
            subtitle="1 / 2   Город и способ получения" if first else "2 / 2   "+("Адрес доставки" if self.state["delivery"]=="delivery" else "Пункт самовывоза")
            canvas.text(x+2,y+2,subtitle[:w-4],style(Theme.accent))
            focus=self.state["input_focus"]
            suggestion=self.address_suggestion(focus,self.state.get(focus,"")) if focus in ("street","house") and self.state.get(focus) else ""
            hint=self.state["form_error"] or ("↓ "+suggestion if suggestion else "")
            if hint:canvas.text(x+2,y+h-3,hint[:w-4],style(Theme.accent))
        for name, label, px, py, size in self.dialog_controls(canvas.width, canvas.height):
            selected = kind == "login" and name == "auth:" + self.state.get("auth_focus", "") or (name.startswith("field:") and self.state["input_focus"] == name.split(":")[1]) or name == self.state["delivery"] or (name == "department:" + str(self.state["department"]))
            auth_field = name in ("auth:name","auth:password","auth:confirm")
            panel_field=name.startswith("panel:input:")
            if auth_field or panel_field or name.startswith("field:"):
                key = name.split(":")[-1]
                value = self.state.get(("auth_" if auth_field else "") + key, "")
                if auth_field and key != "name":
                    value = "•" * len(value)
                if panel_field:
                    selected=self.state.get("account_focus")==key
                    value=self.state.get("profile_edit",{}).get(key,"") if self.state.get("account_page") in ("profile","edit-user","edit-order") else self.state.get("ticket_subject" if key=="subject" else "account_text","")
                    if key in ("current","password"):value="●"*len(value)
                caption = label if auth_field else label.split(":",1)[0]
                raised = selected or bool(value)
                fill = (43,32,25) if selected else (29,29,29)
                if raised:
                    canvas.text(px+1,py-1,caption[:size-2],style(Theme.accent if selected else (165,165,165)))
                value = (value + (" ▏" if selected else "")) if raised else caption
                canvas.text(px,py,(" "+value[-max(1,size-2):]).ljust(size),style((235,235,235) if raised else (160,160,160),fill))
            else:
                if kind=="service" and name in ("support","github"):
                    self.draw_service_card(canvas,name,label,px,py,size)
                elif kind=="login" and self.state.get("account_page")=="home" and name.startswith("panel:") and name!="panel:logout":
                    self.draw_home_card(canvas,name,label,px,py,size,h)
                elif kind=="location" and name in ("delivery","pickup"):
                    fill=(52,39,30) if selected else (29,28,27)
                    edge=Theme.accent if selected else (95,89,82)
                    canvas.rectangle(px,py-2,size,6,style(edge,fill))
                    self.draw_panel_icon(canvas,name,px+size//2,py-1,False,fill)
                    caption=("✓ " if selected else "")+label
                    canvas.text(px+1,py+2,caption[:size-2].center(size-2),style((249,237,228),fill))
                elif name in ("panel:logout","location:save","panel:cancel","panel:confirm-cancel","panel:keep-order","panel:edit","panel:complete","checkout:confirm","checkout:back","receipt:profile") or (kind=="receipt" and name=="dialog:close" and label=="Готово"):
                    level=canvas.level(name,px,py,size)
                    fill=blend((57,39,34),(113,61,44),level) if name in ("panel:logout","panel:cancel","panel:confirm-cancel") else blend((41,39,37),(78,69,60),level) if name in ("panel:keep-order","panel:edit","checkout:back","receipt:profile") else blend((132,63,29),Theme.accent,level)
                    self.pill(canvas,px,py,size,("↪ " if name=="panel:logout" else "")+label,(255,238,226),fill,(22,22,22))
                elif name.startswith("panel:detail:"):
                    continue
                else:self.control(canvas, name, label, px, py, size, selected or name in ("panel:send","panel:reply","panel:save-profile","panel:save-edit","receipt:profile"))


    def home_card_height(self, height):
        rows = 2 if self.is_admin() else 1
        return max(1, (height - 10 - (rows - 1)) // rows)

    def draw_panel_icon(self, canvas, name, center, top, large, bg):
        masks = {
            "delivery": ("1111110000","1000011100","1000010010","1000010001","1111111111","1011001101","0011001100","0000000000"),
            "pickup": ("0011111100","0110000110","1100000011","1111111111","0100000010","0101100010","0101100010","0111111110"),
            "support": ("0011111100","0100000010","1000000001","1010101001","1000000001","0111111110","0010100000","0011000000"),
            "github": ("00111111100","01111111110","11101110111","11000000011","11000000011","11100000111","11110001111","01100000110"),
            "profile": ("0001110000","0010001000","0010001000","0001110000","0011111000","0100000100","1000000010","1111111110"),
            "orders": ("0011111100","0010000100","0010110100","0010000100","0010110100","0010000100","0010000100","0011111100"),
            "users": ("0110001100","1001010010","0110001100","0000000000","0110001100","1001010010","1001010010","1111011110"),
        }
        mask = masks[name]
        if large:
            mask = tuple("".join(bit * 2 for bit in line) for line in mask for _ in range(2))
        dots = ((1,8),(2,16),(4,32),(64,128))
        x = center - ((len(mask[0])+1)//2)//2
        for row in range(0,len(mask),4):
            line = []
            for col in range(0,len(mask[0]),2):
                value = sum(dots[dy][dx] for dy in range(4) for dx in range(2)
                            if col+dx<len(mask[0]) and mask[row+dy][col+dx]=="1")
                line.append(chr(0x2800+value))
            canvas.text(x,top+row//4,"".join(line),style((242,235,226),bg))

    def draw_home_card(self,canvas,name,label,x,y,width,dialog_height):
        height = self.home_card_height(dialog_height)
        hover = canvas.level(name,x,y,width,height)
        bg = (22,22,22)
        edge = blend((110,100,92),Theme.accent,hover)
        if height>=3:
            canvas.rectangle(x,y,width,height,style(edge,bg))
        key = name.split(":")[-1]
        icon = {"tickets":"support","admin-tickets":"support","admin-orders":"orders"}.get(key,key)
        large = height>=8 and width>=15
        icon_rows = 4 if large else 2
        if height>=5:
            top = y+1+max(0,(height-3-icon_rows)//2)
            self.draw_panel_icon(canvas,icon,x+width//2,top,large,bg)
        else:
            label = {"profile":"◎","orders":"▤","users":"◉","support":"✉"}[icon]+" "+label
        inner=max(1,width-2)
        if len(label)>inner:
            label=label[:inner-1]+"…"
        canvas.text(x+1,y+max(0,height-2),label.center(inner),style((248,238,229),bg))

    def draw_service_card(self,canvas,name,label,x,y,width):
        _,_,_,height=self.dialog_bounds(canvas.width,canvas.height)
        radius=self.service_card_radius(height)
        hover=canvas.level(name,x,y-radius,width,radius*2+1)
        bg=(22,22,22)
        edge=blend((104,99,93),(197,181,165),hover)
        canvas.rectangle(x,y-radius,width,radius*2+1,style(edge,bg))
        large=radius>=5 and width>=26
        self.draw_panel_icon(canvas,name,x+width//2,y-(2 if large else 1),large,bg)
        canvas.text(x+1,y+radius-1,label.center(width-2),style((248,248,248),bg))

    def save_receipt_profile(self):
        order=self.state.get("receipt",{})
        account=self.state.get("account")
        if not account or order.get("account")!=account or self.state.get("receipt_profile_saved"):
            return
        store=self.account_store()
        users=store.read()
        if account not in users:return
        fields=("recipient","phone","city")
        if order.get("delivery")=="delivery":
            fields+=("street","house","apartment")
        users[account].setdefault("profile",{}).update({key:order[key] for key in fields if key in order})
        try:
            store.write(users)
        except OSError:
            self.state["receipt_profile_error"]="Не удалось сохранить профиль"
            return
        self.state["receipt_profile_saved"]=True
        self.state.pop("receipt_profile_error",None)
        self.apply_profile()

    def rebuild_address(self):
        self.state["address"] = self.state["street"] + (", " + self.state["house"] if self.state["house"] else "") + (", кв. " + self.state["apartment"] if self.state["apartment"] else "")

    def save_location(self):
        if self.state.get("location_step",0)==0:
            focus="street" if self.state["delivery"]=="delivery" else ("recipient" if self.state["checkout"] else "phone")
            self.state.update(location_step=1,input_focus=focus,form_error="")
            return
        if self.state["delivery"] == "delivery" and (not self.state["street"].strip() or not self.state["house"].strip()):
            self.state["form_error"] = "Укажите улицу и номер дома"
            return
        if self.state["phone"] and len(re.sub(r"\D","",self.state["phone"])) != 11:
            self.state["form_error"] = "Проверьте номер телефона"
            return
        if self.state["checkout"] and (not self.state["recipient"].strip() or not self.state["phone"].strip()):
            self.state.update(form_error="Укажите имя и телефон", input_focus="recipient" if not self.state["recipient"].strip() else "phone")
            return
        self.state["form_error"] = ""
        self.state["dialog"] = "review" if self.state["checkout"] else None
        self.state["input_focus"] = None
        self.rebuild_address()

    def save_order(self):
        if not self.state["cart"]:
            return
        order_id=uuid.uuid4().hex[:12]
        order={key:self.state[key] for key in ("recipient","phone","city","address","delivery","department","street","house","apartment")}
        order.update(id=order_id,total=self.cart_total(),items=list(self.state["cart"].values()),account=self.state.get("account"),status="active")
        try:
            path=self.root/"memory"/"orders"
            path.mkdir(parents=True,exist_ok=True)
            with (path/(order_id+".json")).open("x",encoding="utf-8") as file:
                json.dump(order,file,ensure_ascii=False,indent=2)
        except OSError:
            self.state["form_error"]="Не удалось сохранить заказ"
            return
        self.active_order_cache=(None,None)
        self.state.update(cart={}, dialog="receipt", checkout=False, order_id=order_id, receipt=order, receipt_profile_saved=False, receipt_profile_error="")

    def search_bounds(self, width, height):
        w = min(68, max(12, width - 4))
        progress = self.state["search_progress"]
        y = height - 1 - round(5 * progress)
        return ((width - w) // 2, y, w, 5)

    def draw_search(self, canvas):
        if self.state["search_progress"] < 0.01:
            return
        x, y, w, h = self.search_bounds(canvas.width, canvas.height)
        canvas.rectangle(x, y, w, h, style(blend((70, 70, 70), Theme.accent, min(1, max(0, self.state["search_progress"]))), (23, 23, 23)))
        canvas.text(x + 2, y + 1, "Поиск по меню · Esc — закрыть", Theme.gray)
        value = self.state["query_input"] or "Название, ингредиент или блюдо"
        if self.state["search_active"]:
            cursor = self.state["search_cursor"]
            start = max(0, cursor - max(1, w - 5))
            value = self.state["query_input"][start:cursor] + "▏" + self.state["query_input"][cursor:]
        canvas.text(x + 2, y + 2, value[:max(1, w - 4)].ljust(w - 4), style((240, 240, 240), (31, 31, 31)))

    def open_search(self):
        self.state["search_active"] = True
        self.state["page"] = "catalog"
        self.state["dialog"] = None
        self.state["query_age"] = 0.0
        self.state["search_cursor"] = len(self.state["query_input"])

    def close_search(self):
        self.state["search_active"] = False
        self.state["query_input"] = ""
        self.state["query"] = ""
        self.state["target_scroll"] = 0.0
        self.state["scroll"] = 0.0
        self.state["version"] += 1

    def cart_total(self):
        return sum((item["quantity"] * item["price"] for item in self.state["cart"].values()))

    def modal_cart_line(self):
        modal = self.state["modal"]
        if not modal:
            return None
        p = self.by_id[modal["pid"]]
        options = sorted(((str(m["id"]), n) for m, n in self.selected_options(p, modal)))
        for key, item in self.state["cart"].items():
            existing = sorted(((str(mid), count) for mid, count in item.get("options", [])))
            if item["pid"] == modal["pid"] and existing == options and (sorted(item.get("comments", [])) == sorted(modal["comments"])):
                return (key, item)
        return None

    def adjust_modal_cart(self, delta):
        line = self.modal_cart_line()
        if line:
            key, item = line
            item["quantity"] += delta
            if item["quantity"] <= 0:
                del self.state["cart"][key]
        elif delta > 0:
            modal = self.state["modal"]
            amount = modal["quantity"]
            modal["quantity"] = 1
            self.add_configured()
            self.state["modal"] = modal
            modal["quantity"] = amount
        else:
            self.state["modal"]["error"] = "Этот вариант ещё не добавлен"

    def line_description(self, item):
        p = self.by_id.get(item["pid"], {})
        mods = {str(m["id"]): m["name"] for m in p.get("available_modifiers", [])}
        return ", ".join((mods.get(mid, mid) + (f" ×{count}" if count > 1 else "") for mid, count in item.get("options", [])))

    def adjust_line(self, index, delta):
        lines = list(self.state["cart"].items())
        if not 0 <= index < len(lines):
            return
        key, item = lines[index]
        item["quantity"] += delta
        if item["quantity"] <= 0:
            del self.state["cart"][key]

    def product_pixels(self, p):
        candidates = [p.get("photo")] + (p.get("photos") or [])
        candidates += [m.get("photo") for m in p.get("available_modifiers", []) if m.get("id") == p.get("id")]
        return next((self.images[url] for url in candidates if url in self.images and len(self.images[url]) == 960), None)

    def update_pointer(self, position, width, height):
        self.state["banner_hover"] = Banner(self).hit_test(width, height, position) is not None
        if self.state["modal"] or self.state["dialog"] or self.state["page"] == "cart":
            self.state["peek_wanted"] = False
            return
        target = FloatingMenu(self).hit_test(width, height, position)
        x, y, w, h, *_ = CartView(self).layout(width, height, True)
        inside = x <= position[0] < x + w and y - 4 <= position[1] < y + h
        self.state["peek_wanted"] = target == "cart" or (inside and self.state["peek_progress"] > 0.05)

    def tick(self, delta, width, height):
        showing=self.order_detail_open()
        takeoff=self.state.get("order_detail_alpha",0.)
        target=float(showing)
        factor=1. if os.environ.get("TATSUMAKI_REDUCED_MOTION")=="1" else 1-math.exp(-delta/.075)
        alpha=takeoff+(target-takeoff)*factor
        if abs(alpha-target)<.015:alpha=target
        if alpha!=takeoff:
            self.state.update(order_detail_alpha=alpha,version=self.state["version"]+1)

        account=self.state.get("account")
        self.state["session_check"]=self.state.get("session_check",0)+delta
        if account and self.state["session_check"]>=1:
            self.state["session_check"]=0
            try:
                blocked=self.account_store().read().get(account,{}).get("banned",False)
            except (OSError,ValueError):
                blocked=False
            if blocked:
                self.state.update(account=None,recipient="",phone="",street="",house="",apartment="",address="")
                self.open_account()
                self.state.update(auth_error="Аккаунт заблокирован",version=self.state["version"]+1)
        self.tick_base(delta, width, height)
        if self.state["dialog"]=="service" and self.state.get("service_progress",0)<1:
            self.state["service_progress"]=min(1,self.state.get("service_progress",0)+delta/.22)
            self.state["version"]+=1
        self.state["clock"] += delta
        moving = False
        for key, velocity, target in [("search_progress", "search_velocity", float(self.state["search_active"])), ("results_progress", "results_velocity", 1.0)]:
            old = self.state[key]
            self.state[key], self.state[velocity] = bounce(self.state[key], self.state[velocity], target, delta)
            moving |= abs(old - self.state[key]) > 0.0001
        self.state["query_age"] += delta
        if self.state["query_age"] > 0.045 and self.state["query"] != self.state["query_input"]:
            self.state["query"] = self.state["query_input"]
            self.state["scroll"] = 0.0
            self.state["target_scroll"] = 0.0
            self.state["results_progress"] = 0.0
            self.state["results_velocity"] = 0.0
            moving = True
        for p in set(self.state["badges"]) | {item["pid"] for item in self.state["cart"].values()}:
            q = self.quantity(p)
            state = self.state["badges"].setdefault(p, {"value": 0.0, "velocity": 0.0, "count": q})
            if q:
                state["count"] = q
            old = state["value"]
            state["value"], state["velocity"] = bounce(old, state["velocity"], float(q > 0), delta)
            moving |= abs(old - state["value"]) > 0.0001
        previous = self.state["peek_progress"]
        if self.state["peek_wanted"]:
            self.state["peek_hold"]=0.2
        else:
            self.state["peek_hold"]=max(0.,self.state["peek_hold"]-delta)
        goal=float(self.state["peek_hold"]>0 and not self.state["dialog"] and not self.state["modal"] and self.state["page"]!="cart")
        motion=1. if os.environ.get("TATSUMAKI_REDUCED_MOTION")=="1" else 1-math.exp(-delta/(.085 if goal else .12))
        self.state["peek_progress"] += (goal - self.state["peek_progress"]) * motion
        if abs(goal - self.state["peek_progress"]) < 0.01:
            self.state["peek_progress"] = goal
        moving |= previous != self.state["peek_progress"]
        previous = self.state["cart_scroll"]
        maximum = max(0, len(self.state["cart"]) * 5 + 23 - max(1, height - self.geometry(width, height)[2] - 1))
        self.state["cart_target"] = max(0, min(maximum, self.state["cart_target"]))
        self.state["cart_scroll"] += (self.state["cart_target"] - self.state["cart_scroll"]) * (1 - math.exp(-delta / 0.085))
        moving |= abs(previous - self.state["cart_scroll"]) > 0.001
        self.state["banner_time"] += delta
        if self.state["banner_time"] > 7 and (not self.state["query"]) and (not self.state["search_active"]) and (not self.state["modal"]) and (not self.state["dialog"]) and (not self.state["banner_hover"]) and (self.state["page"] == "catalog") and (os.environ.get("TATSUMAKI_REDUCED_MOTION") != "1"):
            self.state["banner"] = (self.state["banner"] + 1) % len(self.banners)
            self.state["banner_time"] = 0.0
            self.state["banner_fade"] = 0.0
            moving = True
        if self.state["banner_fade"] < 1:
            self.state["banner_fade"] = min(1.0, self.state["banner_fade"] + delta / 0.35)
            moving = True
        if moving:
            self.state["version"] += 1

    def hit_test(self, width, height, position):
        if self.state["dialog"]:
            x, y, w, h = self.dialog_bounds(width, height)
            for name, label, px, py, size in self.dialog_controls(width, height):
                if (abs(py-position[1])<=self.service_card_radius(h) if self.state["dialog"]=="service" and name in ("support","github") else py-1<=position[1]<=py+2 if name.startswith("panel:detail:") else py<=position[1]<py+self.home_card_height(h) if self.state["dialog"]=="login" and self.state.get("account") and self.state.get("account_page")=="home" and name.startswith("panel:") and name!="panel:logout" else py-2<=position[1]<=py+3 if self.state["dialog"]=="location" and name in ("delivery","pickup") else py==position[1]) and px <= position[0] < px + size:
                    return name
            if not x <= position[0] < x + w or not y <= position[1] < y + h:
                return "dialog:close"
            return None
        if self.state["modal"]:
            return ProductPopup(self).hit_test(width, height, position)
        if self.state["search_progress"] > 0.2:
            x, y, w, h = self.search_bounds(width, height)
            if x <= position[0] < x + w and y <= position[1] < y + h:
                return "search:focus"
        if self.state["peek_progress"] > 0.15:
            target = CartView(self).hit_test(width, height, position, True)
            if target:
                return target
        target = FloatingMenu(self).hit_test(width, height, position)
        if target:
            return target
        if self.state["page"] == "cart":
            return CartView(self).hit_test(width, height, position)
        x,w,top,_=self.geometry(width,height)
        row=top-round(self.state["scroll"])
        if self.active_order() and x<=position[0]<x+w and max(top,row)<=position[1]<min(height-1,row+4):
            return "active-order"
        return CategoryBar(self).hit_test(width, height, position) or Banner(self).hit_test(width, height, position) or ProductGrid(self).hit_test(width, height, position)

    def handle_event(self, event, width, height):
        kind = event[0]
        if kind == "search":
            self.open_search()
            self.state["version"] += 1
            return
        if self.state["dialog"]=="login" and self.state.get("account") and self.account_event(event,width,height):
            self.state["version"]+=1
            return
        if self.state["dialog"] == "login" and kind in ("text", "key"):
            field = "auth_" + self.state["auth_focus"]
            if kind == "text" and (not self.state.get("account")):
                self.state[field] = (self.state[field] + event[1])[:128]
                self.state["auth_error"] = ""
            elif kind == "key":
                key = event[1]
                if key == 27:
                    self.state.update(dialog=None, auth_password="", auth_confirm="")
                elif key == 9:
                    fields = ["name","password"] + (["confirm"] if self.state["auth_mode"]=="register" else [])
                    self.state["auth_focus"]=fields[(fields.index(self.state["auth_focus"])+1)%len(fields)]
                elif key == 8:
                    self.state[field] = self.state[field][:-1]
                elif key == 13 and (not self.state.get("account")):
                    if self.state["auth_focus"]=="name":self.state["auth_focus"]="password"
                    elif self.state["auth_focus"]=="password" and self.state["auth_mode"]=="register":self.state["auth_focus"]="confirm"
                    else:self.submit_account()
            self.state["version"] += 1
            return
        if kind == "text":
            char = event[1]
            vk = event[2] if len(event) > 2 else 0
            if self.state["dialog"] == "location" and self.state["input_focus"] in ("recipient", "street", "house", "apartment", "phone"):
                field = self.state["input_focus"]
                if field != "phone" or all((c in "+0123456789 ()-" for c in char)):
                    self.state[field] = self.format_phone(self.state[field] + char) if field=="phone" else (self.state[field] + char)[:100 if field == "street" else 24]
                self.state["form_error"] = ""
                self.rebuild_address()
            elif self.state["search_active"]:
                pos = self.state["search_cursor"]
                self.state["query_input"] = (self.state["query_input"][:pos] + char + self.state["query_input"][pos:])[:120]
                self.state["search_cursor"] = min(120, pos + len(char))
                self.state["query_age"] = 0.0
            elif (char.lower() == "f" or vk == 70) and (not self.state["modal"]) and (not self.state["dialog"]):
                self.open_search()
            elif (char.lower() == "k" or vk == 75) and (not self.state["modal"]) and (not self.state["dialog"]):
                self.state["page"] = "catalog" if self.state["page"] == "cart" else "cart"
            self.state["version"] += 1
            return
        if kind == "key":
            key = event[1]
            if key in range(32, 91) and key not in (33, 34, 35, 36, 37, 38, 39, 40, 46) and (self.state["search_active"] or (self.state["dialog"] == "location" and self.state["input_focus"])):
                value = virtual_character(key)
                if value:
                    self.handle_event(("text", value, key), width, height)
                return
            if self.state["dialog"]:
                if key == 27:
                    self.state["checkout"]=False
                    self.state["dialog"] = None
                    self.state["input_focus"] = None
                elif key == 40 and self.state["dialog"]=="location" and self.state["input_focus"] in ("street","house"):
                    field=self.state["input_focus"]
                    suggestion=self.address_suggestion(field,self.state[field])
                    if suggestion:self.state[field]=suggestion;self.rebuild_address()
                elif key == 9 and self.state["dialog"]=="location":
                    fields = ["recipient","street","house","apartment","phone"] if self.state["delivery"]=="delivery" else ["recipient","phone"]
                    if self.state["checkout"] and self.profile().get("phone"):fields.remove("phone")
                    focus=self.state["input_focus"]
                    self.state["input_focus"]=fields[(fields.index(focus)+1)%len(fields)] if focus in fields else fields[0]
                elif key == 8 and self.state["input_focus"] in ("recipient", "street", "house", "apartment", "phone"):
                    field = self.state["input_focus"]
                    self.state[field] = self.format_phone("".join(c for c in self.state[field] if c.isdigit())[:-1]) if field=="phone" else self.state[field][:-1]
                    self.rebuild_address()
                elif key == 13:
                    if self.state["dialog"] == "location":
                        self.save_location()
                    elif self.state["dialog"]=="review":self.save_order()
                    else:
                        self.state["dialog"] = None
                self.state["version"] += 1
                return
            if self.state["search_active"]:
                if key == 27:
                    self.close_search()
                elif key == 8 and self.state["search_cursor"]:
                    pos = self.state["search_cursor"]
                    self.state["query_input"] = self.state["query_input"][:pos - 1] + self.state["query_input"][pos:]
                    self.state["search_cursor"] -= 1
                    self.state["query_age"] = 0.0
                elif key == 46:
                    pos = self.state["search_cursor"]
                    self.state["query_input"] = self.state["query_input"][:pos] + self.state["query_input"][pos + 1:]
                    self.state["query_age"] = 0.0
                elif key in (37, 39):
                    self.state["search_cursor"] = max(0, min(len(self.state["query_input"]), self.state["search_cursor"] + (-1 if key == 37 else 1)))
                elif key == 36:
                    self.state["search_cursor"] = 0
                elif key == 35:
                    self.state["search_cursor"] = len(self.state["query_input"])
                elif key == 13:
                    self.state["search_active"] = False
                self.state["version"] += 1
                return
            if key == 70 and (not self.state["modal"]):
                self.open_search()
                self.state["version"] += 1
                return
        if kind == "wheel":
            if self.state["dialog"]:
                return
            if self.state["peek_progress"] > 0.2:
                x, y, w, h, *_ = CartView(self).layout(width, height, True)
                if x <= event[2][0] < x + w and y <= event[2][1] < y + h:
                    self.state["peek_offset"] = max(0, min(max(0, len(self.state["cart"]) * 4 - (h - 5)), self.state["peek_offset"] - event[1] * 2))
                    self.state["version"] += 1
                    return
            if self.state["page"] == "cart" and (not self.state["modal"]):
                self.state["cart_target"] -= event[1] * 3
                self.state["version"] += 1
                return
        if kind == "click":
            target = self.hit_test(width, height, event[1])
            if target == "service":
                self.state.update(dialog="service",service_progress=0.0)
            elif target == "support":
                if self.state.get("account"):
                    self.state.update(dialog="login",account_page="tickets",account_offset=0,account_focus=None)
                else:
                    self.open_account()
                    self.state["support_after_login"]=True
                    self.state["auth_error"]="Войдите, чтобы создать тикет"
            elif target == "github":
                self.state["external"] = "https://github.com/SayGGGo/Tatsumaki/"
                self.state["dialog"] = None
            elif target == "support:open":
                self.state["external"] = self.selected_city()["socials"]["VK"][0]
            elif target == "login":
                self.open_account()
            elif target in ("auth:name", "auth:password", "auth:confirm"):
                self.state["auth_focus"] = target.split(":")[1]
            elif target == "auth:submit":
                self.submit_account()
            elif target == "auth:toggle":
                self.state.update(auth_mode="register" if self.state["auth_mode"] == "login" else "login", auth_error="", auth_password="", auth_confirm="", auth_focus="name")
            elif target == "auth:logout":
                self.state.update(account=None, dialog=None, auth_password="")
            elif target == "login:open":
                self.state["external"] = "https://atamansushi.ru/"
            elif target=="active-order":
                entry=self.active_order()
                if entry:
                    path,record=entry
                    self.open_account()
                    self.state.update(account_page="detail",account_group="orders",account_list="orders",account_path=path,account_record=record,confirm_cancel=False)
            elif target in ("delivery", "pickup"):
                if self.state["dialog"] != "location":
                    self.state.update(checkout=False,location_step=0)
                self.state.update(delivery=target,dialog="location",input_focus=None,form_error="")
            elif target == "location":
                self.state.update(checkout=False,location_step=0)
                self.state["dialog"] = "location"
                self.state["input_focus"] = "street" if self.state["delivery"] == "delivery" else "phone"
            elif target == "city":
                self.state["dialog"] = "city"
            elif target and target.startswith("city:"):
                self.state["city"] = self.selected_city().get("sub", [self.selected_city()["name"]])[int(target.split(":")[1])]
                self.state["dialog"] = "location"
            elif target and target.startswith("department:"):
                self.state["department"] = int(target.split(":")[1])
            elif target and target.startswith("field:"):
                self.state["input_focus"] = target.split(":")[1]
            elif target == "location:back":
                self.state.update(location_step=0,input_focus=None,form_error="")
            elif target == "location:save":
                self.save_location()
            elif target == "dialog:close":
                self.state.update(dialog=None, input_focus=None, auth_password="", auth_confirm="", checkout=False)
            elif target in ("cart", "cart:open"):
                self.state["page"] = "cart"
                self.state["peek_wanted"] = False
                self.state["peek_progress"] = 0.0
                self.state["search_active"] = False
            elif target in ("brand", "cart:back"):
                self.state["page"] = "catalog"
            elif target == "cart:clear":
                self.state["cart"] = {}
            elif target == "cart:details" and self.state["cart"]:
                self.apply_profile()
                self.state.update(dialog="location",checkout=True,location_step=0,input_focus=None,form_error="")
            elif target == "receipt:profile":
                self.save_receipt_profile()
            elif target == "checkout:confirm":
                self.save_order()
            elif target == "checkout:back":
                self.state.update(dialog="location",location_step=1,input_focus="recipient")
            elif target and target.startswith("line:"):
                _, direction, index = target.split(":")
                self.adjust_line(int(index), 1 if direction == "+" else -1)
            elif target in ("rec:prev", "rec:next"):
                self.state["rec_start"] += -1 if target.endswith("prev") else 1
            elif target and target.startswith("banner:"):
                if target == "banner:open":
                    self.select_category(self.banners[self.state["banner"]]["category"], width, height)
                else:
                    self.state["banner"] = (self.state["banner"] + (-1 if target.endswith("prev") else 1)) % len(self.banners)
                    self.state["banner_fade"] = 0.0
                    self.state["banner_time"] = 0.0
            elif target == "search:focus":
                self.state["search_active"] = True
            elif target == "modal:cartminus":
                self.adjust_modal_cart(-1)
            elif target == "modal:cartplus":
                self.adjust_modal_cart(1)
            else:
                self.handle_event_base(event, width, height)
            self.state["version"] += 1
            return
        self.handle_event_base(event, width, height)

    def draw_cart_preview(self,canvas):
        self.fade_layer(canvas,self.state["peek_progress"],lambda: CartView(self).draw(canvas,True))

    def fade_layer(self,canvas,opacity,draw):
        if opacity>=1:
            draw()
            return
        original_rows=[row[:] for row in canvas.rows]
        original_colors=[row[:] for row in canvas.colors]
        draw()
        colors={}
        def rgb(code):
            if code not in colors:
                values={}
                for channel,r,g,b in re.findall(r"(38|48);2;(\d+);(\d+);(\d+)",code):
                    values[channel]=(int(r),int(g),int(b))
                colors[code]=(values.get("38",(200,198,195)),values.get("48",(16,16,16)))
            return colors[code]
        for y,row in enumerate(canvas.rows):
            for x,ch in enumerate(row):
                old=original_colors[y][x]
                new=canvas.colors[y][x]
                if ch==original_rows[y][x] and old==new:continue
                old_fg,old_bg=rgb(old)
                fg,bg=rgb(new)
                mixed=blend(old_bg,bg,opacity)
                if opacity<.13:
                    canvas.rows[y][x]=original_rows[y][x]
                    color=blend(old_fg,bg,opacity)
                else:
                    color=blend(old_bg,fg,opacity)
                canvas.colors[y][x]=style(color,mixed)

    def order_detail_open(self):
        return self.state.get("dialog")=="login" and self.state.get("account_page")=="detail" and self.state.get("account_group")=="orders" and bool(self.state.get("account"))

    def draw_order_overlay(self,canvas):
        alpha=self.state.get("order_detail_alpha",0.)
        if self.order_detail_open():
            self.fade_layer(canvas,alpha,lambda: self.draw_dialog(canvas))
        elif alpha>0 and not self.state["dialog"] and not self.state["modal"] and self.state.get("account") and self.state.get("account_page")=="detail" and self.state.get("account_group")=="orders":
            self.state["dialog"]="login"
            try:
                self.fade_layer(canvas,alpha,lambda: self.draw_dialog(canvas))
            finally:
                self.state["dialog"]=None

    def render(self, width, height, mouse=(-1, -1), hover=1.0, as_canvas=False):
        width = max(1, width)
        height = max(1, height)
        if width < 32 or height < 18:
            return self.micro_render(width, height)
        canvas = Canvas(width, height, mouse, hover)
        if self.state["page"] == "cart":
            CartView(self).draw(canvas)
        else:
            ProductGrid(self).draw(canvas)
            Banner(self).draw(canvas)
            self.draw_active_order(canvas)
        top = self.geometry(width, height)[2]
        for row in range(min(top, height)):
            canvas.text(0, row, " " * width, Theme.gray)
        FloatingMenu(self).draw(canvas)
        if self.state["page"] == "catalog":
            CategoryBar(self).draw(canvas)
        if self.state["peek_progress"] > 0.01 and (not self.state["modal"]) and (not self.state["dialog"]):
            self.draw_cart_preview(canvas)
        if self.state["modal"]:
            ProductPopup(self).draw(canvas)
        if self.state["dialog"] and not self.order_detail_open():
            self.draw_dialog(canvas)
        self.draw_order_overlay(canvas)
        self.draw_search(canvas)
        return canvas if as_canvas else canvas.render()

    def micro_render(self, width, height):
        canvas = Canvas(width, height)
        compact = ["Tatsumaki", "F · поиск  |  К · корзина", self.state["query_input"] or self.categories[self.state["category"]]]
        if self.state["page"] == "cart":
            compact = ["Tatsumaki · Корзина", money(self.cart_total())] + [str(item["quantity"]) + " × " + item["name"] for item in self.state["cart"].values()]
        elif self.state["modal"]:
            p = self.by_id[self.state["modal"]["pid"]]
            compact = [p["name"], money(self.configured_price(p, self.state["modal"])), "Enter: добавить · Esc: назад"]
        elif self.state["dialog"]:
            compact = ["Tatsumaki", self.state["city"], self.state["address"] or "Введите адрес", "Enter: сохранить · Esc: назад"]
        elif self.state["search_active"]:
            compact = ["Поиск: " + self.state["query_input"], "Esc: закрыть"]
        if height >= 4 and width >= 6 and (self.state["page"] == "catalog") and (not self.state["modal"]) and (not self.state["dialog"]):
            products = [p for p in self.products if matches(p, self.state["query"])]
            index = min(len(products) - 1, max(0, round(self.state["scroll"] / 14))) if products else 0
            if products:
                p = products[index]
                compact += textwrap.wrap(p["name"], max(1, width))[:2] + [money(p.get("min_price") or p.get("price", 0))]
        for row, line in enumerate(compact[:height]):
            canvas.text(0, row, line[:width], Theme.white if row == 0 else Theme.dim)
        return canvas.render()


# --- запуск ---
def run():
    app = Tatsumaki()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    if not sys.stdout.isatty():
        size = shutil.get_terminal_size((80, 24))
        sys.stdout.write(app.render(size.columns, size.lines, hover={}))
        return

    kernel = mode = handle = None
    if os.name == "nt":
        kernel = ctypes.windll.kernel32
        handle = kernel.GetStdHandle(-11)
        mode = ctypes.c_ulong()
        if kernel.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel.SetConsoleMode(handle, mode.value | 4)
        else:
            mode = None

    mouse = MouseInput()
    animation = HoverAnimation()
    large = LargeTerminal(app.root / "data" / "terminal_font.json")
    previous_key = previous_frame = previous_size = None
    last_tick = time.monotonic()
    links = (
        "https://github.com/SayGGGo/Tatsumaki/",
        "https://atamansushi.ru/",
        "https://vk.com/ataman_sushi",
    )

    sys.stdout.write("\033[?1049h\033[?25l\033[?7l")
    sys.stdout.flush()
    try:
        while True:
            size = terminal_size()
            layout = large.layout(size)
            expanded = layout != size
            app.full_width = expanded
            width, height = layout
            position = large.position(mouse.poll(), size, layout)
            app.update_pointer(position, width, height)
            for event in mouse.drain():
                if expanded and event[0] in ("move", "click", "release", "wheel"):
                    event = (*event[:-1], large.position(event[-1], size, layout))
                app.handle_event(event, width, height)

            link = app.state.pop("external", None)
            if link in links:
                webbrowser.open(link)

            now = time.monotonic()
            app.tick(min(.1, now - last_tick), width, height)
            last_tick = now
            levels = animation.update(app.hit_test(width, height, position), now)
            key = (size, app.state["version"], tuple(sorted((k, round(v, 3)) for k, v in levels.items())))
            if key != previous_key:
                frame = app.render(width, height, position, levels, as_canvas=expanded)
                if terminal_size() != size:
                    continue
                if expanded:
                    commands = large.frame(frame, size)
                    previous_frame = None
                else:
                    large.size = None
                    commands, previous_frame = frame_update(frame, previous_frame, width, height, resized=size != previous_size)
                previous_size = size
                previous_key = key
                if commands:
                    sys.stdout.write(commands)
                    sys.stdout.flush()

            time.sleep(1 / 60)
    except KeyboardInterrupt:
        pass
    finally:
        mouse.close()

        sys.stdout.write("\033[?7h\033[?25h\033[?1049l")
        sys.stdout.flush()
        if mode is not None:
            kernel.SetConsoleMode(handle, mode.value)


if "__main__" == __name__: # 0% ai code
    run()
