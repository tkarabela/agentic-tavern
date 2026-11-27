"""The chat-first mode (TASK-047, devel RES-014): a game is the raw chat, and a turn is one writer call whose request is
built as SillyTavern builds it for a chat-completion endpoint, from a SillyTavern preset, the card's own text and the
persona.

``preset`` reads a preset file, ``macros`` substitutes SillyTavern's macros, ``prompt`` builds the request (with the
in-chat injections at their depths and the prompt's cap, cut in blocks). ``book`` keeps the book of people, places and
things and chooses what the writer is shown of it, and ``keeper`` builds the keeper's request (TASK-048).
``game.chat`` plays the turns.
"""
