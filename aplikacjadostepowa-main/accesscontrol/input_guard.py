"""One alert per burst of wall-controller start requests."""
from collections import deque
from time import monotonic


class StartRequestGuard:
    def __init__(self, clock=monotonic):
        self.clock = clock
        self.presses = deque()
        self.last = None
        self.alerted = False

    def press(self):
        now = self.clock()
        if self.last is not None and now - self.last >= 30:
            self.presses.clear()
            self.alerted = False
        self.last = now
        while self.presses and now - self.presses[0] > 10:
            self.presses.popleft()
        self.presses.append(now)
        if len(self.presses) >= 5 and not self.alerted:
            self.alerted = True
            return True
        # Only the last five requests are needed to detect a burst.
        while len(self.presses) > 5:
            self.presses.popleft()
        return False
