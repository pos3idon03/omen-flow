"""Tool loaders, one module per kind of source.

A tool that fails raises, or its answer begins with "Error:". Else it counts as done. One that changes nothing for a
person, and whose name does not say so, is declared: see ``app.utils.tool_outcome.changes_outside``.
"""
