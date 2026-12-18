"""Shared presentation evaluation infrastructure.

The pipeline extracts a common slide state, runs the requested layer checks,
and turns their evidence into scores and reports. Layer-specific rules live
in l1.constraints, l2.fidelity and l3.quality.
"""

__version__ = "0.5.13"

# Extraction changes invalidate cached state. 1.2 additionally reads fill alpha
# from the fill itself rather than confusing it with an outline's alpha. 1.6
# resolves run colour through the paragraph's a:defRPr before the theme tx1
# fallback, so a colour declared once at paragraph level is no longer read as
# black (which manufactured contrast violations on dark-header text). 1.7 reads
# picture crop fractions and a Laplacian sharpness probe, without which a
# deliberately cropped image is indistinguishable from a squashed one. 1.9
# limits table ink below the authored frame to contiguous cell-text fragments,
# excluding captions, source notes, and page footers from table overflow. 1.10
# records shape outlines, measures a multi-line frame's last line as its own ink
# part, matches translucent runs by their blended colour, and ignores another
# shape's caption when finding a table's ink bottom. 1.11 requires a strong
# run-colour seed for ink fragments without a stroke interior, so neighbouring
# antialiasing cannot masquerade as punctuation and create text collisions.
# 1.12 records a coarse opacity grid for pictures with an alpha channel, so a
# translucent overlay texture is not mistaken for an opaque cover over text.
# 1.13 preserves peak image alpha and maximum gradient-stop opacity. 1.14 also
# attributes rendered frames laid out at a preset's inset text box (ellipse,
# roundRect, ...) by unique text inside the shape, instead of leaving them unmeasured.
EXTRACT_VERSION = "1.14"
