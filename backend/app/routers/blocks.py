"""Reusable blocks for the freeform editor: save a selection once, insert it into any signature.

Inserting copies the block into the signature, so editing or deleting a block never changes a signature
that already uses it; each signature still goes through its own approval.
"""
import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import audit, freeform
from ..auth import ADMIN_OR_DEPT, current_user, require_role
from ..db import get_db
from ..designer import DesignError
from ..models import Employee, SavedBlock

router = APIRouter(prefix="/api/blocks", tags=["blocks"])
READERS = ("admin", "dept_admin", "auditor")
MAX_BLOCKS = 100
MAX_BLOCK_NODES = 40


def block_out(b: SavedBlock) -> dict:
    return {"id": b.id, "name": b.name, "nodes": json.loads(b.nodes), "w": b.w, "h": b.h,
            "created_by": b.created_by, "created_at": b.created_at}


class BlockIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    nodes: list[dict] = Field(min_length=1, max_length=MAX_BLOCK_NODES)


def _count(nodes: list[dict]) -> int:
    return sum(1 + _count(n.get("children") or []) for n in nodes)


def clean(nodes: list[dict]) -> tuple[list[dict], int, int]:
    """The nodes checked like a signature's, moved so the block starts at 0,0, and its size."""
    try:
        wrapped = freeform.normalize({"settings": {"width": 700}, "nodes": [
            {"id": "block", "type": "group", "x": 0, "y": 0, "w": 700, "h": freeform.MAX_HEIGHT, "children": nodes}]})
    except DesignError as exc:
        raise HTTPException(422, {"problems": [str(exc)]}) from exc
    kids = wrapped["nodes"][0]["children"]
    if _count(kids) > MAX_BLOCK_NODES:
        raise HTTPException(422, {"problems": [f"A block can have at most {MAX_BLOCK_NODES} elements"]})
    x0, y0 = min(n["x"] for n in kids), min(n["y"] for n in kids)
    for n in kids:
        n["x"], n["y"] = n["x"] - x0, n["y"] - y0
    return kids, max(n["x"] + n["w"] for n in kids), max(n["y"] + n["h"] for n in kids)


@router.get("")
def list_blocks(db: Session = Depends(get_db), _: Employee = Depends(require_role(*READERS))):
    return [block_out(b) for b in db.scalars(select(SavedBlock).order_by(SavedBlock.name))]


@router.post("")
def create_block(body: BlockIn, db: Session = Depends(get_db), user: Employee = Depends(require_role(*ADMIN_OR_DEPT))):
    if db.scalar(select(func.count()).select_from(SavedBlock)) >= MAX_BLOCKS:
        raise HTTPException(409, f"There are already {MAX_BLOCKS} blocks. Delete one you no longer use first.")
    nodes, w, h = clean(body.nodes)
    b = SavedBlock(name=body.name.strip(), nodes=json.dumps(nodes), w=w, h=h, created_by=user.email)
    db.add(b)
    db.flush()
    audit.record(db, user.email, "block.created", "block", b.id, name=b.name, elements=_count(nodes))
    db.commit()
    return block_out(b)


@router.delete("/{block_id}")
def delete_block(block_id: int, db: Session = Depends(get_db), user: Employee = Depends(current_user)):
    """Whoever saved it, or an admin. Signatures that already use it keep their copy."""
    b = db.get(SavedBlock, block_id)
    if b is None:
        raise HTTPException(404, "Not found")
    if user.role != "admin" and b.created_by != user.email:
        raise HTTPException(403, "Only an admin or whoever saved this block can delete it")
    audit.record(db, user.email, "block.deleted", "block", b.id, name=b.name)
    db.delete(b)
    db.commit()
    return {"ok": True}
