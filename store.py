class Store:
    """Keeps key-value pairs in memory. Everything is lost when the process stops."""

    def __init__(self) -> None:
        self._data: dict[str, str] = {}

    def set(self, key: str, value: str) -> None:
        self._data[key] = value

    def get(self, key: str) -> str:
        """Return the saved value, or raise KeyError if the key was never saved."""
        return self._data[key]
