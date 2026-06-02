import httpx
import logging
import xml.etree.ElementTree as ET

logger = logging.getLogger(__name__)


def is_currency_question(text: str) -> bool:
    lowered = text.lower()
    return "курс" in lowered and any(
        word in lowered for word in ("доллар", "доллара", "usd", "евро", "eur", "рубл", "рубль")
    )


async def get_cbr_currency_rates() -> str:
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.get("https://www.cbr.ru/scripts/XML_daily.asp")
            resp.raise_for_status()
            root = ET.fromstring(resp.content)
    except Exception as e:
        logger.error(f"Ошибка получения курса ЦБ РФ: {e}")
        return ""

    date = root.attrib.get("Date", "")
    wanted = {"USD": "доллар США", "EUR": "евро"}
    lines = [f"Курсы ЦБ РФ на {date}:"]
    for valute in root.findall("Valute"):
        char_code = valute.findtext("CharCode")
        if char_code in wanted:
            nominal = valute.findtext("Nominal", "1")
            value = valute.findtext("Value", "")
            lines.append(f"{nominal} {char_code} ({wanted[char_code]}) = {value} RUB")
    lines.append("Источник: https://www.cbr.ru/scripts/XML_daily.asp")
    return "\n".join(lines)
