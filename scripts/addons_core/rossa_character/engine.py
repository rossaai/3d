# SPDX-License-Identifier: GPL-2.0-or-later
"""The character engine's place. It has one entry, `command(op, params)`, which answers with what JSON can hold and
raises ValueError with words for the person. An object it makes carries the custom property `rossa_character`."""


def command(op, params):
    raise ValueError(op + " needs the character engine, which this build of the 3D editor does not have yet")
