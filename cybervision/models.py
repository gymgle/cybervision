"""Data model for a recognition rule."""

from dataclasses import dataclass, field


@dataclass
class Rule:
    name: str
    image_path: str
    key: str
    threshold: float = 0.90
    cooldown: float = 1.0
    enabled: bool = True
    # Pixel offset from the matched-region centre.  (0, 0) = click centre.
    click_offset_x: int = 0
    click_offset_y: int = 0
    last_triggered: float = field(default=0.0, init=False, repr=False, compare=False)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "image_path": self.image_path,
            "key": self.key,
            "threshold": self.threshold,
            "cooldown": self.cooldown,
            "enabled": self.enabled,
            "click_offset_x": self.click_offset_x,
            "click_offset_y": self.click_offset_y,
        }

    @staticmethod
    def from_dict(d: dict) -> "Rule":
        return Rule(
            name=str(d.get("name", "")),
            image_path=str(d.get("image_path", "")),
            key=str(d.get("key", "")),
            threshold=float(d.get("threshold", 0.90)),
            cooldown=float(d.get("cooldown", 1.0)),
            enabled=bool(d.get("enabled", True)),
            click_offset_x=int(d.get("click_offset_x", 0)),
            click_offset_y=int(d.get("click_offset_y", 0)),
        )
