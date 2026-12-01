"""parrot.knowledge.wiki.glossary — glossary of internal terms (FEAT-917).

Import submodules directly. The public lazy export map is added by TASK-5787, once every exported
module exists; this module must never import anything eagerly, because the coding-host prompt hook
imports ``glossary.matcher`` / ``glossary.bank`` / ``glossary.render`` and must stay light.
"""
