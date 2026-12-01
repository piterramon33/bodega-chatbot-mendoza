"""Spanish-aware text helpers shared by the offline embedder, the offline LLM and intents."""
import re
import unicodedata

# Common Spanish (and a few English) words that carry no meaning for retrieval.
STOP = set(
    """
    a al algo alguna alguno algunos ante antes aca alla bajo bien cada como con contra cual cuales
    cuando de del desde dos durante e el ella ellas ellos en entre era eres es esa esas ese eso
    esos esta estan estas este esto estos estoy fue ha hay la las le les lo los mas me mi mis mucho muy
    nada ni no nos nosotros o otra otro para pero poco por porque pues que quien se sea ser si sin
    sobre soy su sus tambien te tenes tengo tiene tienen todo todos tu tus un una uno unos unas usted
    ustedes vos y ya yo
    hola buenas buen dia tardes noches gracias porfa favor quiero quisiera queria saber decime decir
    podes podrias puedo puede pueden gustaria hacer hago necesito necesitamos necesita falta conviene
    consultar preguntar pregunta contame contas sabes info informacion che
    the of and to is are what how
    """.split()
)
# Words that appear in almost every document of this corpus (the winery's own name).
# They carry no signal for a lexical retriever, so they are dropped like stopwords.
STOP |= {"bodega", "ejemplo", "andes"}

# Tiny synonym map so the offline (lexical) mode understands everyday phrasings.
# Real embeddings do not need it; it only makes OFFLINE=1 demos less brittle.
SYNONYMS = {
    "sale": "precio", "salen": "precio", "cuesta": "precio", "cuestan": "precio", "vale": "precio",
    "valen": "precio", "costo": "precio", "precios": "precio", "tarifa": "precio", "tarifas": "precio",
    "abren": "horario", "abre": "horario", "abierto": "horario", "cierran": "horario", "cierra": "horario",
    "horarios": "horario", "hora": "horario", "horas": "horario",
    "perro": "mascota", "perros": "mascota", "gato": "mascota", "mascotas": "mascota",
    "chicos": "menores", "ninos": "menores", "hijos": "menores",
    "cancelo": "cancelar", "cancelacion": "cancelar",
    "silla": "accesible", "ruedas": "accesible", "discapacidad": "accesible",
    "donde": "ubicacion", "direccion": "ubicacion", "queda": "ubicacion",
}


def normalize(text: str) -> str:
    """Lowercase and strip accents (á -> a, ñ -> n) so 'Torrontés' matches 'torrontes'."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def _stem(word: str) -> str:
    # Very light plural stripping: "visitas" -> "visita", "vinos" -> "vino".
    if len(word) > 4 and word.endswith("es") and not word.endswith("ses"):
        return word[:-2]
    if len(word) > 3 and word.endswith("s"):
        return word[:-1]
    return word


def tokens(text: str) -> list[str]:
    out = []
    for w in re.findall(r"[a-z0-9]+", normalize(text)):
        if w in STOP:
            continue
        out.append(_stem(SYNONYMS.get(w, w)))
    return out
