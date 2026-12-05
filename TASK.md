# Opdracht
Implementeer `slugify.slugify(text: str) -> str` in `slugify/__init__.py`.
Regels:
1. Kleine letters; diakrieten verwijderen (é -> e) via `unicodedata`.
2. Alles wat geen a-z of 0-9 is wordt een enkel koppelteken; geen koppeltekens aan begin of eind.
3. Lege invoer of invoer zonder bruikbare tekens geeft `""`.
4. Alleen standaardbibliotheek; wijzig geen bestanden in `tests/`.
Werkwijze: draai de tests, pas alleen `slugify/__init__.py` aan, werk de README bij met één voorbeeld.
Lever op in een nieuwe branch `claude/slugify` en open een draft-PR met een korte samenvatting.
