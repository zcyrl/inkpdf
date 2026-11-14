"""Small, explicit undo/redo stack over operations."""

from __future__ import annotations

from typing import Iterable

from .ops import Operation


class UndoStack:
    def __init__(self, ops: Iterable[Operation] | None = None) -> None:
        self.ops: list[Operation] = list(ops or [])
        self.redo_ops: list[Operation] = []

    def push(self, op: Operation) -> None:
        self.ops.append(op)
        self.redo_ops.clear()

    def can_undo(self) -> bool:
        return bool(self.ops)

    def can_redo(self) -> bool:
        return bool(self.redo_ops)

    def undo(self) -> Operation | None:
        if not self.ops:
            return None
        op = self.ops.pop()
        self.redo_ops.append(op)
        return op

    def redo(self) -> Operation | None:
        if not self.redo_ops:
            return None
        op = self.redo_ops.pop()
        self.ops.append(op)
        return op

    def clear(self) -> None:
        self.ops.clear()
        self.redo_ops.clear()
