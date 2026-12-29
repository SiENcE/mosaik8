"""The SMS / Game Gear 2bpp tile upload, eleven times as fast as the port's.

Their VDP stores every tile at 4bpp, so each 2bpp tile a program uploads is
expanded on the way in. GBDK does it pixel by pixel through a nibble map
(`_current_2bpp_palette`: which CRAM entry each of the four pixel values
becomes), about 14,000 cycles a tile: four animated tiles cost a whole display
frame and a 160-tile room load over half a second.

The maps programs really use all put pixel value n on entry `slot * 4 + n`, with
value 0 either there too (a background tile) or on entry 0 (a sprite, whose
entry 0 is the transparent one). For those the four planes need no pixel loop:

    plane 0 = the low byte, plane 1 = the high byte,
    plane 2 / 3 = bit 0 / 1 of the slot, over every pixel (background) or over
                  the pixels that are not value 0 (sprite: low | high)

So this module DEFINES `set_tile_2bpp_data` itself, under the port's own name
and calling convention: every upload in the program (set_bkg_data,
set_sprite_data, the glyph buffer, the inline forms in <sms/sms.h>) lands here
with no call site changed, and the linker leaves the library's routine out (it
is the bigger of the two). A program that names any OTHER map
(`palette.set_2bpp(0x3470)`, or a value only known at run time) keeps GBDK's.
"""
from ..ast_nodes import (ArrayAccess, ArrayLiteral, ASTNode, FieldAccess,
                         FunctionCall, Identifier, Literal, VarDecl)
import dataclasses


def plain_map(value) -> bool:
    """True for a nibble map the fast upload can draw: values 1..3 on
    slot*4 + 1..3 and value 0 on slot*4 or on entry 0."""
    n = [(value >> (4 * k)) & 15 for k in range(4)]
    slot = n[1] & 12
    return n[1:] == [slot + 1, slot + 2, slot + 3] and n[0] in (0, slot)


def _walk(node):
    if isinstance(node, ASTNode):
        yield node
        for f in dataclasses.fields(node):
            yield from _walk(getattr(node, f.name))
    elif isinstance(node, (list, tuple)):
        for x in node:
            yield from _walk(x)


def _int(node):
    return (node.value if isinstance(node, Literal)
            and isinstance(node.value, int)
            and not isinstance(node.value, bool) else None)


def only_plain_maps(program) -> bool:
    """Is every nibble map the program can select one the fast upload draws?
    A literal answers for itself, `TABLE[i]` for each element of a const array
    of literals; anything else is unknown, which means no."""
    calls, tables = [], {}
    for node in _walk(program):
        if (isinstance(node, FunctionCall)
                and isinstance(node.function, FieldAccess)
                and isinstance(node.function.object, Identifier)
                and (node.function.object.name, node.function.field)
                == ('palette', 'set_2bpp')):
            calls.append(node.arguments[0] if node.arguments else None)
        if (isinstance(node, VarDecl) and node.is_const
                and isinstance(node.initializer, ArrayLiteral)):
            tables.setdefault(node.name, []).append(
                [_int(e) for e in node.initializer.elements])
    for arg in calls:
        if isinstance(arg, ArrayAccess) and isinstance(arg.array, Identifier):
            rows = tables.get(arg.array.name)
            values = [v for row in rows for v in row] if rows else [None]
        else:
            values = [_int(arg)]
        if any(v is None or not plain_map(v) for v in values):
            return False
    return True


class GbdkTile2bppMixin:
    # Any of these makes the program link the 2bpp upload.
    _TILE2BPP_VERBS = (('bkg', 'set_data'), ('bkg', 'set_data_pal'),
                       ('bkg', 'set_data_vbl'), ('sprite', 'set_data'))

    def _tile2bpp_wanted(self, program) -> bool:
        return (self.platform in ('sms', 'gamegear')
                and any(self._program_uses_call(program, *v)
                        for v in self._TILE2BPP_VERBS)
                and only_plain_maps(program))

    def _emit_gbdk_tile2bpp(self):
        """The definition, in the resident unit only (the bank units call it
        through GBDK's own prototype)."""
        if not self.tile2bpp_used:
            return
        for line in _SOURCE.strip("\n").split("\n"):
            self.emit(line)


# Between two VDP data writes there are at least 28 T-states, the pace GBDK's
# own native upload (outi + jr) keeps while the picture is being drawn.
_SOURCE = """
/* The 2bpp -> 4bpp tile upload, in place of GBDK's (which expands pixel by
   pixel, ~14,000 cycles a tile; this is ~1,100). It draws the maps whose
   values 1..3 sit on slot*4 + 1..3 - the only ones this program selects. */
uint16_t _current_2bpp_palette = 0x3210;
void set_tile_2bpp_data(uint16_t start, uint16_t ntiles, const void *src,
                        uint16_t palette) Z88DK_CALLEE PRESERVES_REGS(iyh, iyl) NAKED {
    (void)start; (void)ntiles; (void)src; (void)palette;
__asm
        ld hl, #__shadow_OAM_OFF   ; an ISR leaves the VDP alone while it is set
        inc (hl)
        pop de                     ; the return address
        pop hl                     ; start
        add hl, hl
        add hl, hl
        add hl, hl
        add hl, hl
        add hl, hl
        ld a, l                    ; the VDP write address: 0x4000 + tile * 32
        di
        out (#0xBF), a
        ld a, h
        or a, #0x40
        ei
        out (#0xBF), a
        pop bc                     ; ntiles
        pop hl                     ; src
        ex de, hl                  ; DE = src
        ex (sp), hl                ; HL = the nibble map, the return address back
        push ix
        ld a, c
        or a, b
        jr z, 3$
        ld b, c                    ; tiles (256 = 0)
        push bc
        ld a, l
        and a, #0x0C               ; value 0 on its slot: the whole plane is set
        add a, #0xFF
        sbc a, a
        ld c, a                    ; C = 0xFF, or 0 for a transparent value 0
        ld a, h
        rrca
        rrca
        rrca
        sbc a, a                   ; the slot's bit 0
        ex de, hl                  ; HL = src
        ld e, d
        ld d, a                    ; D = plane 2's mask
        ld a, e
        and a, #0x08
        add a, #0xFF
        sbc a, a
        ld e, a                    ; E = plane 3's mask
        pop ix
        .db 0xDD
        ld l, #8                   ; ixl = rows, ixh = tiles
2$:
        ld a, (hl)
        out (#0xBE), a             ; plane 0
        ld b, a
        inc hl
        ld a, (hl)
        out (#0xBE), a             ; plane 1
        inc hl
        or a, b
        or a, c
        ld b, a
        and a, d
        out (#0xBE), a             ; plane 2
        ld a, b
        and a, e
        nop
        nop
        nop
        out (#0xBE), a             ; plane 3
        .db 0xDD
        dec l
        jp nz, 2$
        .db 0xDD
        ld l, #8
        .db 0xDD
        dec h
        jr nz, 2$
3$:
        pop ix
        ld hl, #__shadow_OAM_OFF
        dec (hl)
        ret
__endasm;
}
"""
