class Problem(Exception):
    """Something the user can act on. The message is shown as it is."""


class Stopped(Exception):
    """The person asked us to stop."""
