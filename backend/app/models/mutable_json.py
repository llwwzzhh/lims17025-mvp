"""Recursive SQLAlchemy mutable JSON containers.

SQLAlchemy's built-in MutableDict/MutableList only observe mutations at the
root container. These subclasses propagate nested dict/list changes as well.
"""
from sqlalchemy.ext.mutable import MutableDict, MutableList


class NestedMutableDict(MutableDict):
    def __init__(self, *args, **kwargs):
        self._nested_parent = None
        super().__init__()
        self.update(*args, **kwargs)

    @classmethod
    def coerce(cls, key, value):
        if value is None or isinstance(value, cls):
            return value
        if isinstance(value, dict):
            return cls(value)
        return MutableDict.coerce(key, value)

    def _attach(self, value):
        if isinstance(value, (NestedMutableDict, NestedMutableList)):
            value._nested_parent = self
        return value

    def __setitem__(self, key, value):
        super().__setitem__(key, self._attach(_coerce_nested(value)))
        self.changed()

    def __delitem__(self, key):
        super().__delitem__(key)
        self.changed()

    def update(self, *args, **kwargs):
        incoming = dict(*args, **kwargs)
        for key, value in incoming.items():
            dict.__setitem__(self, key, self._attach(_coerce_nested(value)))
        if incoming:
            self.changed()

    def setdefault(self, key, default=None):
        if key not in self:
            self[key] = default
        return self[key]

    def pop(self, key, *default):
        value = dict.pop(self, key, *default)
        self.changed()
        return value

    def popitem(self):
        value = dict.popitem(self)
        self.changed()
        return value

    def clear(self):
        if self:
            dict.clear(self)
            self.changed()

    def __ior__(self, other):
        self.update(other)
        return self

    def changed(self):
        super().changed()
        if self._nested_parent is not None:
            self._nested_parent.changed()


class NestedMutableList(MutableList):
    def __init__(self, iterable=()):
        self._nested_parent = None
        super().__init__()
        self.extend(iterable)

    @classmethod
    def coerce(cls, key, value):
        if value is None or isinstance(value, cls):
            return value
        if isinstance(value, list):
            return cls(value)
        return MutableList.coerce(key, value)

    def _attach(self, value):
        if isinstance(value, (NestedMutableDict, NestedMutableList)):
            value._nested_parent = self
        return value

    def __setitem__(self, index, value):
        if isinstance(index, slice):
            value = [self._attach(_coerce_nested(item)) for item in value]
        else:
            value = self._attach(_coerce_nested(value))
        super().__setitem__(index, value)
        self.changed()

    def __delitem__(self, index):
        super().__delitem__(index)
        self.changed()

    def append(self, value):
        list.append(self, self._attach(_coerce_nested(value)))
        self.changed()

    def extend(self, values):
        values = [self._attach(_coerce_nested(value)) for value in values]
        if values:
            list.extend(self, values)
            self.changed()

    def insert(self, index, value):
        list.insert(self, index, self._attach(_coerce_nested(value)))
        self.changed()

    def pop(self, index=-1):
        value = list.pop(self, index)
        self.changed()
        return value

    def remove(self, value):
        list.remove(self, value)
        self.changed()

    def clear(self):
        if self:
            list.clear(self)
            self.changed()

    def reverse(self):
        list.reverse(self)
        self.changed()

    def sort(self, *args, **kwargs):
        list.sort(self, *args, **kwargs)
        self.changed()

    def __iadd__(self, values):
        self.extend(values)
        return self

    def __imul__(self, count):
        list.__imul__(self, count)
        for value in self:
            self._attach(value)
        self.changed()
        return self

    def changed(self):
        super().changed()
        if self._nested_parent is not None:
            self._nested_parent.changed()


def _coerce_nested(value):
    if isinstance(value, NestedMutableDict) or isinstance(value, NestedMutableList):
        return value
    if isinstance(value, dict):
        return NestedMutableDict(value)
    if isinstance(value, list):
        return NestedMutableList(value)
    return value
