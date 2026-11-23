"""Branch opening calendar maintained by branch staff."""
from datetime import date, timedelta


class BranchCalendar:
    def __init__(self, closures: set[date] | None = None, closed_weekdays: set[int] | None = None):
        self.closures = set(closures or ())
        self.closed_weekdays = set(closed_weekdays or ())

    def is_open(self, day: date) -> bool:
        return day not in self.closures and day.weekday() not in self.closed_weekdays

    def next_opening_day(self, day: date) -> date:
        while not self.is_open(day):
            day += timedelta(days=1)
        return day
