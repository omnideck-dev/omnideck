"""The base event payload and the lookup from a payload ``type`` to its class."""

from typing import Any, Literal, get_args, get_origin

from pydantic import BaseModel

_PAYLOAD_CLASSES: dict[str, type["EventPayload"]] = {}


class EventPayload(BaseModel):
    """Base for every event payload.

    A subclass names its ``type`` with a ``Literal`` and becomes loadable by
    that name as soon as it is defined.

    Attributes:
        type: Discriminator naming the payload class.
    """

    type: str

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


def payload_class(event_type: object) -> type[EventPayload]:
    """Return the payload class defined for ``event_type``."""
    if not isinstance(event_type, str) or event_type not in _PAYLOAD_CLASSES:
        raise ValueError(f"Unknown event payload type: {event_type!r}")
    return _PAYLOAD_CLASSES[event_type]


def payload_classes() -> tuple[type[EventPayload], ...]:
    """Return every payload class defined so far, sorted by class name."""
    return tuple(sorted(set(_PAYLOAD_CLASSES.values()), key=lambda cls: cls.__name__))
