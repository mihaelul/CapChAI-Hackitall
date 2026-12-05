from .geometry import Point, rect_center

FINISHED_STATES = ("verifying", "done", "error")


class LabEnvironment:
    def __init__(self, page):
        self.page = page
        self.cursor: Point = (0.0, 0.0)

    def state(self) -> str:
        return self.page.evaluate("window.__lab.state")

    def is_finished(self) -> bool:
        return self.state() in FINISHED_STATES

    def is_running(self) -> bool:
        return self.state() == "running"

    def rects(self) -> dict:
        return self.page.evaluate("window.__lab.rects()")

    def canvas_rect(self) -> dict:
        return self.rects()["canvas"]

    def log(self, kind: str, text: str) -> None:
        self.page.evaluate("e => window.__lab.log(e)", {"kind": kind, "text": text})

    def click_start(self) -> None:
        x, y = rect_center(self.rects()["start"])
        self.page.mouse.move(x, y)
        self.page.mouse.click(x, y)
        self.cursor = (x, y)

    def place_cursor(self, x: float, y: float) -> None:
        self.page.mouse.move(x, y)
        self.cursor = (x, y)
