"""Drive the camera's first-run screens and setup menu through its LCD and QMP."""

from hashlib import sha256
import time


WIDTH, HEIGHT = 960, 640
CYAN = (b"\x16\xaf\xff", b"\x16\xb3\xff")
ORANGE = b"\x96\x32\x00"
WHITE = b"\xdc" * 3
CATEGORIES = (85, 165, 242, 320, 398, 475)
PAGES = (85, 157, 230, 305, 378, 450, 523, 597)
ITEMS = (105, 174, 243, 313, 383, 452, 522, 592)
LANGUAGES = (126, 203, 280, 357, 434, 511)
FOCUS_LEVELS = ("category", "page", "item")
# Ink masks for the language icon and the labels in both GC355 rasterizers.
LANGUAGE_ICON = "27744707820a30df4becd2914c21040689f63f41e51b67652743656039ab9ce4"
SIMPLIFIED_CHINESE = {
    "7b5015865da0fe5e1de261474efa00a2c28f258a688e2810aa795684599a25c9",
    "f43e8837d928e2392f6bda8dc982bd7340d8f1a9d648cd2d150cbe6d91aa31e7",
}
CHINESE_LANGUAGE_ITEM = {
    "c583d013a82ec8638e836c28e8e38b30c2679ee2cb5589f6d75fc503ccde86fe",
    "5c3f134197a0b2fdff861e4a99e5776bea590453f6a7734de6f0e4810219c15f",
}


class Screen:
    def __init__(self, pixels):
        self.pixels = pixels

    def at(self, x, y):
        offset = (y * WIDTH + x) * 3
        return self.pixels[offset:offset + 3]

    def highlight(self, x, rows, colors=CYAN):
        return next((i for i, y in enumerate(rows) if self.at(x, y) in colors), None)

    def startup(self):
        if self.at(220, 55) == self.at(300, 55) and self.at(220, 55) in (
                *CYAN, ORANGE, b"\x3c" * 3):
            return "menu"
        if self.at(480, 62) == self.at(480, 575) == WHITE:
            return "lens-no" if self.at(525, 445) in CYAN else "lens-yes"
        if self.at(480, 262) == self.at(480, 377) == WHITE:
            return "setup-prompt"
        if self.at(1, 100) == b"\x1e" * 3 and self.at(860, 566) == b"\x4e" * 3:
            return "zone"
        set_button = self.at(860, 566) == b"\x4e" * 3
        if set_button and any(all(self.at(x, y) == WHITE for x in (440, 480, 520))
                              for y in (349, 379)):
            return "clock-confirm"
        if (self.at(110, 137) == self.at(800, 137) == b"\x32" * 3
                and self.at(85, 165) in CYAN):
            return "clock-edited" if set_button else "clock"
        # The shooting display has white glyphs in both the top mode strip
        # and bottom exposure strip. Boot screens and setup dialogs lack them.
        if all(sum(self.at(x, y) == WHITE for x in range(left, right, 2)
                   for y in range(top, bottom, 2)) > 70
               for left, top, right, bottom in ((30, 18, 200, 50), (145, 595, 220, 635))):
            return "standby"
        return None

    def focus(self):
        if self.startup() != "menu":
            return None
        for name, x, rows in (("category", 12, CATEGORIES), ("page", 132, PAGES),
                              ("item", 237, ITEMS)):
            index = self.highlight(x, rows)
            if index is not None:
                return name, index
        # Some first pages have a vertically centered tab icon.
        if self.at(220, 55) in CYAN and self.at(135, 10) in CYAN:
            return "page", 0
        return None

    def language(self):
        page = self.highlight(916, (150, 250, 350, 450, 550), (b"\xc8" * 3,))
        row = self.highlight(20, LANGUAGES)
        if page is not None and row is not None:
            return page, row
        return None

    def dark_glyphs(self, left, top, right, bottom):
        mask = bytes(self.at(x, y)[1] < 128 for y in range(top, bottom) for x in range(left, right))
        return sha256(mask).hexdigest()


class CameraMenu:
    def __init__(self, command, screenshot):
        self.command = command
        self.screenshot = screenshot
        self.screen = None

    def wait(self, identify, seconds):
        deadline = time.monotonic() + seconds
        previous = None
        while time.monotonic() < deadline:
            self.command("screendump", filename=str(self.screenshot), format="ppm")
            header, size, depth, pixels = self.screenshot.read_bytes().split(b"\n", 3)
            if (header, size, depth, len(pixels)) == (b"P6", b"960 640", b"255", WIDTH * HEIGHT * 3):
                self.screen = Screen(pixels)
                state = identify(self.screen)
                if state is not None and state == previous:
                    return state
                previous = state
            time.sleep(.15)
        return None

    def tap(self, key):
        if key == "wheel-up":
            event = {"type": "btn", "data": {"button": key}}
        else:
            event = {"type": "key", "data": {"key": {"type": "qcode", "data": key}}}
        for pressed in (True, False):
            self.command("input-send-event",
                         events=[{**event, "data": {**event["data"], "down": pressed}}])
            time.sleep(.1 if pressed else .35)

    def change(self, key, identify, old, label):
        def changed(screen):
            value = identify(screen)
            return value if value != old else None

        for _ in range(4):
            self.tap(key)
            state = self.wait(changed, 1.4)
            if state is not None:
                return state
        raise RuntimeError(f"相机界面未响应：{label}（{old}）")

    def move(self, identify, current, target, label):
        for _ in range(32):
            if current == target:
                return
            if identify == Screen.focus and current[0] != target[0]:
                key = "right" if FOCUS_LEVELS.index(current[0]) < FOCUS_LEVELS.index(target[0]) else "left"
            else:
                key = "down" if current < target else "up"
            current = self.change(key, identify, current, label)
        raise RuntimeError(f"无法选择{label}（{current}）")

    def open(self):
        state = self.wait(Screen.startup, 120)
        actions = dict.fromkeys(("setup-prompt", "zone", "clock-edited",
                                 "clock-confirm", "lens-no", "standby"), "ret")
        actions.update(clock="wheel-up", **{"lens-yes": "right"})
        for _ in range(12):
            if state == "menu":
                return
            if state not in actions:
                break
            state = self.change(actions[state], Screen.startup, state, "完成首次开机设置")
        raise RuntimeError(f"未能打开原厂菜单（{state}）")

    def setup_simplified_chinese(self):
        self.open()
        focus = self.wait(Screen.focus, 5)
        for _ in range(2):
            if focus is None or focus[0] == "category":
                break
            focus = self.change("left", Screen.focus, focus, "返回菜单分类")
        if focus is None or focus[0] != "category":
            raise RuntimeError("无法识别相机菜单分类")
        initial_category = focus
        self.move(Screen.focus, focus, ("category", 3), "设置分类")
        self.move(Screen.focus, ("category", 3), ("page", 6), "其它 1")
        self.move(Screen.focus, ("page", 6), ("item", 5), "语言设置")
        if self.screen.dark_glyphs(833, 420, 925, 482) != LANGUAGE_ICON:
            raise RuntimeError("当前固件的菜单布局与已验证固件不同")

        self.tap("ret")
        language = self.wait(Screen.language, 4)
        if language is None:
            language = self.change("ret", Screen.language, None, "打开语言列表")
        self.move(Screen.language, language, (1, 1), "简体中文")
        self.verify_language_choice()
        focus = self.change("ret", Screen.focus, None, "应用简体中文")
        self.verify_menu_language()

        for _ in range(2):
            if focus[0] == "category":
                break
            focus = self.change("left", Screen.focus, focus, "返回主菜单")
        self.move(Screen.focus, focus, initial_category, "打开主菜单")

    def verify_language_choice(self):
        # The selected row has dark glyphs on solid cyan. Check the actual
        # label before confirming, even if a firmware reorders its languages.
        stamp = self.screen.dark_glyphs(340, 178, 540, 228)
        if stamp not in SIMPLIFIED_CHINESE:
            raise RuntimeError("当前语言列表的布局与已验证固件不同")

    def verify_menu_language(self):
        def chinese_menu(screen):
            if screen.dark_glyphs(250, 425, 455, 479) in CHINESE_LANGUAGE_ITEM:
                return True
            return None

        if not self.wait(chinese_menu, 5):
            raise RuntimeError("相机未切换到简体中文菜单")
