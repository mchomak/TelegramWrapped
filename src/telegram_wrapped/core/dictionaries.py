"""Load explicit local dictionaries for lexical calculations; never infer terms."""
import json
from pathlib import Path
from ..analytics.lexical import LexicalOptions

_SET_FIELDS = frozenset({'stopwords', 'profanity_terms', 'filler_terms', 'thanks_terms', 'apology_terms', 'compliment_terms', 'english_words'})
_MAP_FIELDS = frozenset({'laughter_terms', 'vocative_terms', 'person_aliases', 'place_aliases'})


def load_lexical_options(path):
    """Read UTF-8 JSON containing allowed term lists and alias-to-entity maps.

    Omitted keys retain library defaults. Explicit empty lists/maps remain empty.
    Do not publish supplied dictionaries: they may contain private names.
    """
    def unique_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('duplicate dictionary key')
            result[key] = value
        return result
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8-sig'), object_pairs_hook=unique_pairs)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError('invalid dictionary JSON') from exc
    if not isinstance(data, dict) or set(data) - (_SET_FIELDS | _MAP_FIELDS):
        raise ValueError('unknown dictionary fields')
    options = {}
    def valid(value):
        return isinstance(value, str) and bool(value.strip())
    for key, value in data.items():
        if key in _SET_FIELDS:
            if not isinstance(value, list) or any(not valid(item) for item in value):
                raise ValueError('dictionary terms must be non-empty strings')
            options[key] = frozenset(value)
        else:
            if not isinstance(value, dict) or any(not valid(k) or not valid(v) for k, v in value.items()):
                raise ValueError('dictionary aliases must map non-empty strings to non-empty strings')
            options[key] = dict(value)
    return LexicalOptions(**options)
