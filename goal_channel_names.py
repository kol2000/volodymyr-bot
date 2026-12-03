"""Channel-specific abbreviations, separate from mathematical model identities."""
def aliases(name):
 return ('Tottenhem','Tottenham') if name.casefold() in ('тоттенхэм','тоттенхэм хотспур') else ()
