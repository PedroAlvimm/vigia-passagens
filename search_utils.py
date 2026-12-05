"""Busca de voos no Google Flights e formatação de moeda.

Baseado no search_utils.py do projeto flightclaw/agents (licença MIT, veja LICENSE-flightclaw).

Em dez/2026 o Google passou a recusar a chamada RPC direta (GetShoppingResults
responde com o erro 13). A partir da versão 0.11 a biblioteca `fli` (pacote `flights`)
lê a própria página de resultados do Google Voos; este módulo só adapta essa busca
para o formato que o vigia.py espera.
"""

from fli.models import FlightSearchFilters
from fli.search import SearchFlights

CURRENCY_SYMBOLS = {
    "USD": "$", "GBP": "£", "EUR": "€", "THB": "฿",
    "JPY": "¥", "CNY": "¥", "KRW": "₩", "INR": "₹",
    "AUD": "A$", "CAD": "C$", "SGD": "S$", "HKD": "HK$", "NZD": "NZ$",
    "TWD": "NT$", "MYR": "RM", "PHP": "₱", "IDR": "Rp", "VND": "₫",
    "BRL": "R$", "MXN": "MX$", "CHF": "CHF", "SEK": "kr", "NOK": "kr",
    "DKK": "kr", "PLN": "zł", "CZK": "Kč", "HUF": "Ft",
    "TRY": "₺", "ZAR": "R", "AED": "AED", "SAR": "SAR", "QAR": "QAR",
    "KWD": "KD", "BHD": "BD", "OMR": "OMR", "ILS": "₪",
}


def currency_symbol(code):
    """Símbolo da moeda (R$, $, €...) a partir do código ISO."""
    return CURRENCY_SYMBOLS.get(code, code)


def fmt_price(price, code):
    """Preço formatado com o símbolo da moeda."""
    return f"{currency_symbol(code)}{price:,.0f}"


def search_with_currency(filters: FlightSearchFilters, top_n: int = 5):
    """Busca voos em reais no Google Voos.

    Retorna (resultados, codigo_moeda), onde resultados é uma lista de
    (voo_ou_par, booking_token): um FlightResult para só ida, ou uma tupla
    (ida, volta) para ida e volta. Sem resultados, retorna (None, "BRL").
    """
    results = SearchFlights().search(filters, top_n=min(max(top_n, 1), 10),
                                     currency="BRL", language="pt-BR", country="BR")
    if not results:
        return None, "BRL"
    currency = None
    paired = []
    for item in results:
        last = item[-1] if isinstance(item, tuple) else item
        currency = currency or getattr(last, "currency", None)
        paired.append((item, getattr(last, "booking_token", None)))
    return paired, currency or "BRL"
