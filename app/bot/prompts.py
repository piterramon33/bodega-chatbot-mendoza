"""Every fixed message the bot sends, in one place (Rioplatense Spanish, short)."""

WELCOME = (
    "¡Hola! 👋 Soy el asistente virtual de Bodega Ejemplo Los Andes (una bodega ficticia, de demo). "
    "Te cuento sobre vinos, horarios, visitas y tarifas, y te tomo una solicitud de reserva. ¿En qué te ayudo?"
)
EMPTY = "No me llegó texto 🙂 Escribime tu consulta."
THANKS = "¡De nada! Si necesitás algo más, acá estoy 🍷"

NOT_FOUND = (
    "Eso no lo tengo en mi información, y no quiero inventarte nada. "
    "¿Querés que te pase con una persona del equipo? (sí / no)"
)
NOT_FOUND_IN_FLOW = "Eso no lo tengo en mi información."
DECLINED_HANDOFF = "Dale. Preguntame otra cosa cuando quieras."

HANDOFF_REQUESTED = (
    "Listo, le paso tu consulta a una persona del equipo 🙌 "
    "Te van a escribir por acá en el horario de atención."
)
HANDOFF_UNRESOLVED = (
    "Perdón, no te estoy pudiendo ayudar con esto. Le paso tu consulta a una persona del equipo "
    "para que te responda por acá en el horario de atención."
)
HANDOFF_BIG_GROUP = (
    "Para grupos de más de {max_group} personas la visita la coordina directamente el equipo. "
    "Ya le pasé tu consulta a una persona, que te va a escribir por acá."
)
ADMIN_ALERT = "🔔 Derivación #{id} ({reason}) · canal {channel} · usuario {user}\nÚltimo mensaje: {text}"

# no name or phone: without ADMIN_CHAT_ID the alerts end up in the log
BOOKING_ALERT = (
    "🔔 Solicitud de reserva #{id}: {details}\n"
    "/reservas muestra los datos. Para responder: /confirmar {id} o /rechazar {id}"
)

# --- staff commands -------------------------------------------------------
ADMIN_HELP = (
    "Para responder: /confirmar N o /rechazar N. Después del número podés sumar un mensaje "
    "para el cliente, por ejemplo: /confirmar 3 los esperamos 10:30"
)
ADMIN_USAGE = "Me falta el número de solicitud. Por ejemplo: /{command} 3. Con /reservas ves las pendientes."
ADMIN_NONE = "Todavía no hay solicitudes."
ADMIN_NONE_PENDING = "No hay solicitudes pendientes. Con /reservas todas ves las ya respondidas."
ADMIN_PENDING = "Solicitudes pendientes ({n}):"
ADMIN_ALL = "Todas las solicitudes ({n}):"
ADMIN_MORE = "… y {n} más."
ADMIN_UNKNOWN = "No existe la solicitud #{id}. Con /reservas ves las pendientes."
ADMIN_ALREADY_TOLD = (
    "La solicitud #{id} ya figura como {status} y el cliente ya lo leyó, así que no la cambio. "
    "Si hay un error, llamalo: tel. {phone}."
)
ADMIN_DECIDED = (
    "Listo, la solicitud #{id} quedó {status}: {name} · {details}.\n"
    "El cliente lo lee la próxima vez que escriba. Para avisarle ya, llamalo: tel. {phone}."
)
ADMIN_NOTE = "\nMensaje para el cliente: «{note}»"

SOURCE_LINE = "📄 Fuente: {sources}"
TECH_ERROR = (
    "Uy, tuve un problema técnico y no pude responderte. Probá de nuevo en un rato, "
    "o escribí «quiero hablar con una persona»."
)

# --- booking flow ---------------------------------------------------------
BOOKING_INTRO = "¡Dale! Te tomo una solicitud de reserva (escribí «cancelar» para salir). "
BOOKING_FIRST = "Primero, ¿a nombre de quién?"
BOOKING_START = BOOKING_INTRO + BOOKING_FIRST
# details given in the first message ("para 4 personas el 21/12")
BOOKING_NOTED = "Ya anoté: {details}. "
BOOKING_BAD_DATE = "{hint} Más adelante te pido otra fecha. "
# "¿para cuándo hay disponibilidad?": fixed answer, never left to the model
AVAILABILITY = "La disponibilidad no la veo yo: la confirma el equipo cuando revisa tu solicitud."
ASK = {
    "nombre": "¿A nombre de quién hago la solicitud?",
    "visita": "¿Qué visita querés? Precios por persona:\n{options}",
    "fecha": "¿Para qué fecha? Por ejemplo: 15/03 o 15 de marzo.",
    "personas": "¿Cuántas personas van a ir?",
    "telefono": "¿A qué teléfono te puede contactar el equipo para confirmar?",
    "confirmar": "¿La dejo cargada? (sí / no)",
}
GOT_NAME = "Gracias, {name}. "
GOT_VISIT = "Anotado: {visit}. "
OUT_OF_SEASON = "«{visit}» se hace solo {season}. "
INVALID = {
    "nombre": "No me quedó claro el nombre. Escribime solo nombre y apellido.",
    "visita": "No me quedó claro cuál. Decime el número o el nombre.",
    "fecha": "No entendí la fecha. Probá con el formato día/mes, por ejemplo 15/03.",
    "fecha_pasada": "Esa fecha ya pasó.",
    "fecha_lejana": "Solo tomo solicitudes para los próximos 12 meses.",
    "fecha_anticipacion": "Las reservas se piden con al menos 48 horas de anticipación.",
    "fecha_domingo": "Los domingos no hay visitas.",
    "fecha_cerrado": "Ese día la bodega está cerrada por feriado.",
    "personas": "Decime la cantidad de personas con un número, por ejemplo 4.",
    "telefono": "Ese teléfono no parece válido. Escribilo con código de área, por ejemplo 261 555 0101.",
    "confirmar": "Respondeme «sí» para dejarla cargada o «no» para descartarla.",
}
SUMMARY = "Reviso: {name} · {visit}{date} · {people} · tel. {phone}."
# minors do not pay the visit, so the total is only right when everyone is an adult
PRICE_ONE = " Tarifa: ARS {price}."
PRICE_TOTAL = " Tarifa: ARS {price} por persona, ARS {total} en total si son todos adultos."
BOOKING_DONE = (
    "¡Listo! Dejé tu solicitud #{id} como PENDIENTE. "
    "Ojo: todavía no es una reserva confirmada. El equipo revisa la disponibilidad y te contacta para confirmarla."
)
# the decision of the team, told the next time the customer writes
NOTICE = {
    "confirmada": "✅ El equipo confirmó tu solicitud #{id}: {details}.",
    "rechazada": "❌ El equipo no pudo confirmar tu solicitud #{id}: {details}.",
}
NOTICE_NOTE = " Mensaje del equipo: «{note}»"
STATUS = {
    "pendiente": "Tu solicitud #{id} ({details}) sigue PENDIENTE: el equipo todavía no la respondió.",
    "confirmada": "Tu solicitud #{id} ({details}) está confirmada por el equipo.",
    "rechazada": "Tu solicitud #{id} ({details}) no se pudo confirmar.",
}
BOOKING_DISCARDED = "Ok, la descarté. Si querés empezar de nuevo escribí «reservar»."
BOOKING_CANCELLED = "Listo, cancelé la solicitud. ¿Te ayudo con otra cosa?"
RESUME = "\n\nSeguimos con tu reserva: {ask}"
ALREADY_BOOKING = "Ya estamos armando tu solicitud. "
