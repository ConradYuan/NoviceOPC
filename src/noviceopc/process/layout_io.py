"""Layout files at the process layer: GDSII/OASIS in, polygons out, and the other way round.

The GUI and the CLI both read and write layouts, and neither should own the code: what ``noviceopc opc`` reads is often
what the GUI wrote, so the two have to agree on what a layer is and on how a polygon survives a round trip.

Polygons carry their ``(layer, datatype)`` key, so flattening a hierarchy keeps the layer information the callers group
by. Coordinates stay in nanometres, which is the unit the whole physics stack uses."""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from ..kernel.geometry import Polygon
from ..kernel.layout import Library

Layer = tuple[int, int]                 # (layer, datatype): the key every Polygon carries

_GDS = frozenset({".gds", ".gds2"})
_OASIS = frozenset({".oas", ".oasis"})


def format_of(path: str | Path) -> str:
    """``'gds'`` or ``'oasis'``, judged by the suffix; ``ValueError`` for anything else."""
    suffix = Path(path).suffix.lower()
    if suffix in _GDS:
        return "gds"
    if suffix in _OASIS:
        return "oasis"
    raise ValueError(f"unsupported layout format {suffix or '(none)'!r}; expected .gds, .gds2, .oas or .oasis")


def read_polygons(path: str | Path, cell: str | None = None, merge: bool = False) -> list[Polygon]:
    """Every polygon of the layout, flattened to nm, each with its layer intact.

    `cell` picks a cell by name; by default the single top cell is used, and a hierarchy with several roots is an
    error rather than a guess. `merge=True` unions touching polygons per layer, which reassembles polygons-with-holes
    that GDSII has to split on write -- it also loses the identity of the individual polygons, so it is off by
    default."""
    p = Path(path)
    if format_of(p) == "gds":
        library = Library.read_gds(str(p), merge=merge)
    else:
        library = Library.read_oas(str(p), merge=merge)
    return library.flatten(cell)


def write_polygons(path: str | Path, polys: Sequence[Polygon], cell_name: str = "MASK",
                   library_name: str = "NOVICEOPC", dbu_nm: float = 1.0) -> Path:
    """Write `polys` as a one-cell layout. The suffix decides the format, so a ``.oas`` path gets OASIS."""
    p = Path(path)
    kind = format_of(p)
    library = Library(library_name, dbu_nm=dbu_nm)
    library.new_cell(cell_name).add(*polys)
    if kind == "gds":
        library.write_gds(str(p))
    else:
        library.write_oas(str(p))
    return p


def layers_of(polys: Sequence[Polygon]) -> dict[Layer, list[Polygon]]:
    """Group polygons by their ``(layer, datatype)`` key, keeping the order they came in."""
    out: dict[Layer, list[Polygon]] = {}
    for p in polys:
        out.setdefault(p.key, []).append(p)
    return out


def busiest_layer(polys: Sequence[Polygon]) -> Layer | None:
    """The layer with the most polygons, ties broken by the lower layer number.

    Only a suggestion for a default: the CLI asks for ``--layer`` when a file has more than one, because picking the
    wrong layer silently corrects the wrong geometry."""
    grouped = layers_of(polys)
    if not grouped:
        return None
    return max(grouped, key=lambda k: (len(grouped[k]), -k[0], -k[1]))
