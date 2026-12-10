from typing import Any, Literal, get_args, get_origin, override

from pydantic import BaseModel

_PAYLOAD_CLASSES: dict[str, type["EventPayload"]] = {}


class EventPayload(BaseModel):
    type: str

    @override
    @classmethod
    def __pydantic_init_subclass__(cls, **kwargs: Any) -> None:
        super().__pydantic_init_subclass__(**kwargs)
        annotation = cls.model_fields["type"].annotation
        if get_origin(annotation) is not Literal:
            return
        for event_type in get_args(annotation):
            existing = _PAYLOAD_CLASSES.get(event_type)
            if existing is not None and existing.__qualname__ != cls.__qualname__:
                raise TypeError(f"Event payload type {event_type!r} is already defined by {existing.__qualname__}")
            _PAYLOAD_CLASSES[event_type] = cls


def payload_classes() -> tuple[type[EventPayload], ...]:
    """Return every payload class defined so far, sorted by class name."""
    return tuple(sorted(set(_PAYLOAD_CLASSES.values()), key=lambda cls: cls.__name__))
