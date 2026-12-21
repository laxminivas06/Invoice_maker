"""Centralized ISO 4217 currency registry and formatting utilities."""

from decimal import Decimal, ROUND_HALF_UP, InvalidOperation

# Comprehensive ISO 4217 active currency catalog.
# Each entry: code, name, symbol, country, decimals, locale
CURRENCY_LIST = [
    {"code": "INR", "name": "Indian Rupee", "symbol": "₹", "country": "India", "decimals": 2, "locale": "en_IN"},
    {"code": "USD", "name": "US Dollar", "symbol": "$", "country": "United States", "decimals": 2, "locale": "en_US"},
    {"code": "EUR", "name": "Euro", "symbol": "€", "country": "European Union", "decimals": 2, "locale": "en_IE"},
    {"code": "GBP", "name": "British Pound", "symbol": "£", "country": "United Kingdom", "decimals": 2, "locale": "en_GB"},
    {"code": "AUD", "name": "Australian Dollar", "symbol": "A$", "country": "Australia", "decimals": 2, "locale": "en_AU"},
    {"code": "CAD", "name": "Canadian Dollar", "symbol": "CA$", "country": "Canada", "decimals": 2, "locale": "en_CA"},
    {"code": "SGD", "name": "Singapore Dollar", "symbol": "S$", "country": "Singapore", "decimals": 2, "locale": "en_SG"},
    {"code": "JPY", "name": "Japanese Yen", "symbol": "¥", "country": "Japan", "decimals": 0, "locale": "ja_JP"},
    {"code": "AED", "name": "UAE Dirham", "symbol": "د.إ", "country": "United Arab Emirates", "decimals": 2, "locale": "en_AE"},
    {"code": "SAR", "name": "Saudi Riyal", "symbol": "ر.س", "country": "Saudi Arabia", "decimals": 2, "locale": "en_SA"},
    {"code": "CHF", "name": "Swiss Franc", "symbol": "CHF", "country": "Switzerland", "decimals": 2, "locale": "de_CH"},
    {"code": "CNY", "name": "Chinese Yuan", "symbol": "¥", "country": "China", "decimals": 2, "locale": "zh_CN"},
    {"code": "HKD", "name": "Hong Kong Dollar", "symbol": "HK$", "country": "Hong Kong", "decimals": 2, "locale": "en_HK"},
    {"code": "NZD", "name": "New Zealand Dollar", "symbol": "NZ$", "country": "New Zealand", "decimals": 2, "locale": "en_NZ"},
    {"code": "KRW", "name": "South Korean Won", "symbol": "₩", "country": "South Korea", "decimals": 0, "locale": "ko_KR"},
    {"code": "KWD", "name": "Kuwaiti Dinar", "symbol": "د.ك", "country": "Kuwait", "decimals": 3, "locale": "en_KW"},
    {"code": "BHD", "name": "Bahraini Dinar", "symbol": "د.ب", "country": "Bahrain", "decimals": 3, "locale": "en_BH"},
    {"code": "OMR", "name": "Omani Rial", "symbol": "ر.ع.", "country": "Oman", "decimals": 3, "locale": "en_OM"},
    {"code": "QAR", "name": "Qatari Riyal", "symbol": "ر.ق", "country": "Qatar", "decimals": 2, "locale": "en_QA"},
    {"code": "JOD", "name": "Jordanian Dinar", "symbol": "د.أ", "country": "Jordan", "decimals": 3, "locale": "en_JO"},
    {"code": "TND", "name": "Tunisian Dinar", "symbol": "د.ت", "country": "Tunisia", "decimals": 3, "locale": "en_TN"},
    {"code": "IQD", "name": "Iraqi Dinar", "symbol": "ع.د", "country": "Iraq", "decimals": 3, "locale": "en_IQ"},
    {"code": "LYD", "name": "Libyan Dinar", "symbol": "ل.د", "country": "Libya", "decimals": 3, "locale": "en_LY"},
    {"code": "MYR", "name": "Malaysian Ringgit", "symbol": "RM", "country": "Malaysia", "decimals": 2, "locale": "en_MY"},
    {"code": "THB", "name": "Thai Baht", "symbol": "฿", "country": "Thailand", "decimals": 2, "locale": "th_TH"},
    {"code": "IDR", "name": "Indonesian Rupiah", "symbol": "Rp", "country": "Indonesia", "decimals": 0, "locale": "id_ID"},
    {"code": "PHP", "name": "Philippine Peso", "symbol": "₱", "country": "Philippines", "decimals": 2, "locale": "en_PH"},
    {"code": "VND", "name": "Vietnamese Dong", "symbol": "₫", "country": "Vietnam", "decimals": 0, "locale": "vi_VN"},
    {"code": "TWD", "name": "New Taiwan Dollar", "symbol": "NT$", "country": "Taiwan", "decimals": 2, "locale": "zh_TW"},
    {"code": "BDT", "name": "Bangladeshi Taka", "symbol": "৳", "country": "Bangladesh", "decimals": 2, "locale": "en_BD"},
    {"code": "PKR", "name": "Pakistani Rupee", "symbol": "₨", "country": "Pakistan", "decimals": 2, "locale": "en_PK"},
    {"code": "LKR", "name": "Sri Lankan Rupee", "symbol": "Rs", "country": "Sri Lanka", "decimals": 2, "locale": "en_LK"},
    {"code": "NPR", "name": "Nepalese Rupee", "symbol": "रू", "country": "Nepal", "decimals": 2, "locale": "en_NP"},
    {"code": "BTN", "name": "Bhutanese Ngultrum", "symbol": "Nu.", "country": "Bhutan", "decimals": 2, "locale": "en_BT"},
    {"code": "MVR", "name": "Maldivian Rufiyaa", "symbol": "Rf", "country": "Maldives", "decimals": 2, "locale": "en_MV"},
    {"code": "AFN", "name": "Afghan Afghani", "symbol": "؋", "country": "Afghanistan", "decimals": 2, "locale": "en_AF"},
    {"code": "MMK", "name": "Myanmar Kyat", "symbol": "K", "country": "Myanmar", "decimals": 2, "locale": "en_MM"},
    {"code": "KHR", "name": "Cambodian Riel", "symbol": "៛", "country": "Cambodia", "decimals": 2, "locale": "en_KH"},
    {"code": "LAK", "name": "Lao Kip", "symbol": "₭", "country": "Laos", "decimals": 2, "locale": "en_LA"},
    {"code": "BND", "name": "Brunei Dollar", "symbol": "B$", "country": "Brunei", "decimals": 2, "locale": "en_BN"},
    {"code": "MNT", "name": "Mongolian Tugrik", "symbol": "₮", "country": "Mongolia", "decimals": 2, "locale": "en_MN"},
    {"code": "KZT", "name": "Kazakhstani Tenge", "symbol": "₸", "country": "Kazakhstan", "decimals": 2, "locale": "en_KZ"},
    {"code": "UZS", "name": "Uzbekistani Som", "symbol": "so'm", "country": "Uzbekistan", "decimals": 2, "locale": "en_UZ"},
    {"code": "AZN", "name": "Azerbaijani Manat", "symbol": "₼", "country": "Azerbaijan", "decimals": 2, "locale": "en_AZ"},
    {"code": "GEL", "name": "Georgian Lari", "symbol": "₾", "country": "Georgia", "decimals": 2, "locale": "en_GE"},
    {"code": "AMD", "name": "Armenian Dram", "symbol": "֏", "country": "Armenia", "decimals": 2, "locale": "en_AM"},
    {"code": "ILS", "name": "Israeli New Shekel", "symbol": "₪", "country": "Israel", "decimals": 2, "locale": "he_IL"},
    {"code": "TRY", "name": "Turkish Lira", "symbol": "₺", "country": "Turkey", "decimals": 2, "locale": "tr_TR"},
    {"code": "EGP", "name": "Egyptian Pound", "symbol": "E£", "country": "Egypt", "decimals": 2, "locale": "en_EG"},
    {"code": "ZAR", "name": "South African Rand", "symbol": "R", "country": "South Africa", "decimals": 2, "locale": "en_ZA"},
    {"code": "NGN", "name": "Nigerian Naira", "symbol": "₦", "country": "Nigeria", "decimals": 2, "locale": "en_NG"},
    {"code": "KES", "name": "Kenyan Shilling", "symbol": "KSh", "country": "Kenya", "decimals": 2, "locale": "en_KE"},
    {"code": "GHS", "name": "Ghanaian Cedi", "symbol": "₵", "country": "Ghana", "decimals": 2, "locale": "en_GH"},
    {"code": "MAD", "name": "Moroccan Dirham", "symbol": "د.م.", "country": "Morocco", "decimals": 2, "locale": "en_MA"},
    {"code": "DZD", "name": "Algerian Dinar", "symbol": "د.ج", "country": "Algeria", "decimals": 2, "locale": "en_DZ"},
    {"code": "TZS", "name": "Tanzanian Shilling", "symbol": "TSh", "country": "Tanzania", "decimals": 2, "locale": "en_TZ"},
    {"code": "UGX", "name": "Ugandan Shilling", "symbol": "USh", "country": "Uganda", "decimals": 0, "locale": "en_UG"},
    {"code": "RWF", "name": "Rwandan Franc", "symbol": "FRw", "country": "Rwanda", "decimals": 0, "locale": "en_RW"},
    {"code": "ETB", "name": "Ethiopian Birr", "symbol": "Br", "country": "Ethiopia", "decimals": 2, "locale": "en_ET"},
    {"code": "MUR", "name": "Mauritian Rupee", "symbol": "₨", "country": "Mauritius", "decimals": 2, "locale": "en_MU"},
    {"code": "XOF", "name": "West African CFA Franc", "symbol": "CFA", "country": "West Africa", "decimals": 0, "locale": "fr_SN"},
    {"code": "XAF", "name": "Central African CFA Franc", "symbol": "FCFA", "country": "Central Africa", "decimals": 0, "locale": "fr_CM"},
    {"code": "BRL", "name": "Brazilian Real", "symbol": "R$", "country": "Brazil", "decimals": 2, "locale": "pt_BR"},
    {"code": "MXN", "name": "Mexican Peso", "symbol": "MX$", "country": "Mexico", "decimals": 2, "locale": "es_MX"},
    {"code": "ARS", "name": "Argentine Peso", "symbol": "AR$", "country": "Argentina", "decimals": 2, "locale": "es_AR"},
    {"code": "CLP", "name": "Chilean Peso", "symbol": "CLP$", "country": "Chile", "decimals": 0, "locale": "es_CL"},
    {"code": "COP", "name": "Colombian Peso", "symbol": "CO$", "country": "Colombia", "decimals": 2, "locale": "es_CO"},
    {"code": "PEN", "name": "Peruvian Sol", "symbol": "S/", "country": "Peru", "decimals": 2, "locale": "es_PE"},
    {"code": "UYU", "name": "Uruguayan Peso", "symbol": "$U", "country": "Uruguay", "decimals": 2, "locale": "es_UY"},
    {"code": "PYG", "name": "Paraguayan Guarani", "symbol": "₲", "country": "Paraguay", "decimals": 0, "locale": "es_PY"},
    {"code": "BOB", "name": "Bolivian Boliviano", "symbol": "Bs.", "country": "Bolivia", "decimals": 2, "locale": "es_BO"},
    {"code": "CRC", "name": "Costa Rican Colón", "symbol": "₡", "country": "Costa Rica", "decimals": 2, "locale": "es_CR"},
    {"code": "GTQ", "name": "Guatemalan Quetzal", "symbol": "Q", "country": "Guatemala", "decimals": 2, "locale": "es_GT"},
    {"code": "DOP", "name": "Dominican Peso", "symbol": "RD$", "country": "Dominican Republic", "decimals": 2, "locale": "es_DO"},
    {"code": "JMD", "name": "Jamaican Dollar", "symbol": "J$", "country": "Jamaica", "decimals": 2, "locale": "en_JM"},
    {"code": "TTD", "name": "Trinidad & Tobago Dollar", "symbol": "TT$", "country": "Trinidad and Tobago", "decimals": 2, "locale": "en_TT"},
    {"code": "SEK", "name": "Swedish Krona", "symbol": "kr", "country": "Sweden", "decimals": 2, "locale": "sv_SE"},
    {"code": "NOK", "name": "Norwegian Krone", "symbol": "kr", "country": "Norway", "decimals": 2, "locale": "nb_NO"},
    {"code": "DKK", "name": "Danish Krone", "symbol": "kr", "country": "Denmark", "decimals": 2, "locale": "da_DK"},
    {"code": "ISK", "name": "Icelandic Króna", "symbol": "kr", "country": "Iceland", "decimals": 0, "locale": "is_IS"},
    {"code": "PLN", "name": "Polish Złoty", "symbol": "zł", "country": "Poland", "decimals": 2, "locale": "pl_PL"},
    {"code": "CZK", "name": "Czech Koruna", "symbol": "Kč", "country": "Czech Republic", "decimals": 2, "locale": "cs_CZ"},
    {"code": "HUF", "name": "Hungarian Forint", "symbol": "Ft", "country": "Hungary", "decimals": 2, "locale": "hu_HU"},
    {"code": "RON", "name": "Romanian Leu", "symbol": "lei", "country": "Romania", "decimals": 2, "locale": "ro_RO"},
    {"code": "BGN", "name": "Bulgarian Lev", "symbol": "лв", "country": "Bulgaria", "decimals": 2, "locale": "bg_BG"},
    {"code": "RSD", "name": "Serbian Dinar", "symbol": "din.", "country": "Serbia", "decimals": 2, "locale": "sr_RS"},
    {"code": "UAH", "name": "Ukrainian Hryvnia", "symbol": "₴", "country": "Ukraine", "decimals": 2, "locale": "uk_UA"},
    {"code": "RUB", "name": "Russian Ruble", "symbol": "₽", "country": "Russia", "decimals": 2, "locale": "ru_RU"},
    {"code": "BIF", "name": "Burundian Franc", "symbol": "FBu", "country": "Burundi", "decimals": 0, "locale": "fr_BI"},
    {"code": "DJF", "name": "Djiboutian Franc", "symbol": "Fdj", "country": "Djibouti", "decimals": 0, "locale": "fr_DJ"},
    {"code": "GNF", "name": "Guinean Franc", "symbol": "FG", "country": "Guinea", "decimals": 0, "locale": "fr_GN"},
    {"code": "KMF", "name": "Comorian Franc", "symbol": "CF", "country": "Comoros", "decimals": 0, "locale": "fr_KM"},
    {"code": "VUV", "name": "Vanuatu Vatu", "symbol": "VT", "country": "Vanuatu", "decimals": 0, "locale": "en_VU"},
    {"code": "XPF", "name": "CFP Franc", "symbol": "₣", "country": "French Polynesia", "decimals": 0, "locale": "fr_PF"},
    {"code": "FJD", "name": "Fijian Dollar", "symbol": "FJ$", "country": "Fiji", "decimals": 2, "locale": "en_FJ"},
    {"code": "PGK", "name": "Papua New Guinean Kina", "symbol": "K", "country": "Papua New Guinea", "decimals": 2, "locale": "en_PG"},
    {"code": "BAM", "name": "Bosnia-Herzegovina Convertible Mark", "symbol": "KM", "country": "Bosnia and Herzegovina", "decimals": 2, "locale": "bs_BA"},
    {"code": "ALL", "name": "Albanian Lek", "symbol": "L", "country": "Albania", "decimals": 2, "locale": "sq_AL"},
    {"code": "MKD", "name": "Macedonian Denar", "symbol": "ден", "country": "North Macedonia", "decimals": 2, "locale": "mk_MK"},
    {"code": "MDL", "name": "Moldovan Leu", "symbol": "L", "country": "Moldova", "decimals": 2, "locale": "ro_MD"},
    {"code": "BYN", "name": "Belarusian Ruble", "symbol": "Br", "country": "Belarus", "decimals": 2, "locale": "be_BY"},
    {"code": "BWP", "name": "Botswana Pula", "symbol": "P", "country": "Botswana", "decimals": 2, "locale": "en_BW"},
    {"code": "NAD", "name": "Namibian Dollar", "symbol": "N$", "country": "Namibia", "decimals": 2, "locale": "en_NA"},
    {"code": "ZMW", "name": "Zambian Kwacha", "symbol": "ZK", "country": "Zambia", "decimals": 2, "locale": "en_ZM"},
    {"code": "MWK", "name": "Malawian Kwacha", "symbol": "MK", "country": "Malawi", "decimals": 2, "locale": "en_MW"},
    {"code": "MZN", "name": "Mozambican Metical", "symbol": "MT", "country": "Mozambique", "decimals": 2, "locale": "pt_MZ"},
    {"code": "AOA", "name": "Angolan Kwanza", "symbol": "Kz", "country": "Angola", "decimals": 2, "locale": "pt_AO"},
    {"code": "BBD", "name": "Barbadian Dollar", "symbol": "Bds$", "country": "Barbados", "decimals": 2, "locale": "en_BB"},
    {"code": "BMD", "name": "Bermudian Dollar", "symbol": "BD$", "country": "Bermuda", "decimals": 2, "locale": "en_BM"},
    {"code": "BSD", "name": "Bahamian Dollar", "symbol": "B$", "country": "Bahamas", "decimals": 2, "locale": "en_BS"},
    {"code": "BZD", "name": "Belize Dollar", "symbol": "BZ$", "country": "Belize", "decimals": 2, "locale": "en_BZ"},
    {"code": "KYD", "name": "Cayman Islands Dollar", "symbol": "CI$", "country": "Cayman Islands", "decimals": 2, "locale": "en_KY"},
    {"code": "PAB", "name": "Panamanian Balboa", "symbol": "B/.", "country": "Panama", "decimals": 2, "locale": "es_PA"},
    {"code": "PYG", "name": "Paraguayan Guarani", "symbol": "₲", "country": "Paraguay", "decimals": 0, "locale": "es_PY"},
    {"code": "HNL", "name": "Honduran Lempira", "symbol": "L", "country": "Honduras", "decimals": 2, "locale": "es_HN"},
    {"code": "NIO", "name": "Nicaraguan Córdoba", "symbol": "C$", "country": "Nicaragua", "decimals": 2, "locale": "es_NI"},
    {"code": "GYD", "name": "Guyanese Dollar", "symbol": "G$", "country": "Guyana", "decimals": 2, "locale": "en_GY"},
    {"code": "SRD", "name": "Surinamese Dollar", "symbol": "$", "country": "Suriname", "decimals": 2, "locale": "nl_SR"},
    {"code": "SCR", "name": "Seychellois Rupee", "symbol": "₨", "country": "Seychelles", "decimals": 2, "locale": "en_SC"},
    {"code": "MGA", "name": "Malagasy Ariary", "symbol": "Ar", "country": "Madagascar", "decimals": 2, "locale": "fr_MG"},
    {"code": "CVE", "name": "Cape Verdean Escudo", "symbol": "Esc", "country": "Cape Verde", "decimals": 2, "locale": "pt_CV"},
    {"code": "GMD", "name": "Gambian Dalasi", "symbol": "D", "country": "Gambia", "decimals": 2, "locale": "en_GM"},
    {"code": "SLL", "name": "Sierra Leonean Leone", "symbol": "Le", "country": "Sierra Leone", "decimals": 2, "locale": "en_SL"},
    {"code": "LRD", "name": "Liberian Dollar", "symbol": "L$", "country": "Liberia", "decimals": 2, "locale": "en_LR"},
    {"code": "SOS", "name": "Somali Shilling", "symbol": "Sh.So.", "country": "Somalia", "decimals": 2, "locale": "en_SO"},
    {"code": "SDG", "name": "Sudanese Pound", "symbol": "ج.س.", "country": "Sudan", "decimals": 2, "locale": "en_SD"},
    {"code": "YER", "name": "Yemeni Rial", "symbol": "﷼", "country": "Yemen", "decimals": 2, "locale": "en_YE"},
    {"code": "LBP", "name": "Lebanese Pound", "symbol": "ل.ل", "country": "Lebanon", "decimals": 2, "locale": "en_LB"},
    {"code": "SYP", "name": "Syrian Pound", "symbol": "£S", "country": "Syria", "decimals": 2, "locale": "en_SY"},
    {"code": "KGS", "name": "Kyrgyzstani Som", "symbol": "сом", "country": "Kyrgyzstan", "decimals": 2, "locale": "en_KG"},
    {"code": "TJS", "name": "Tajikistani Somoni", "symbol": "SM", "country": "Tajikistan", "decimals": 2, "locale": "en_TJ"},
    {"code": "TMT", "name": "Turkmenistani Manat", "symbol": "T", "country": "Turkmenistan", "decimals": 2, "locale": "en_TM"},
    {"code": "MOP", "name": "Macanese Pataca", "symbol": "MOP$", "country": "Macau", "decimals": 2, "locale": "zh_MO"},
    {"code": "WST", "name": "Samoan Tala", "symbol": "WS$", "country": "Samoa", "decimals": 2, "locale": "en_WS"},
    {"code": "TOP", "name": "Tongan Paʻanga", "symbol": "T$", "country": "Tonga", "decimals": 2, "locale": "en_TO"},
    {"code": "SBD", "name": "Solomon Islands Dollar", "symbol": "SI$", "country": "Solomon Islands", "decimals": 2, "locale": "en_SB"},
    {"code": "AWG", "name": "Aruban Florin", "symbol": "ƒ", "country": "Aruba", "decimals": 2, "locale": "nl_AW"},
    {"code": "ANG", "name": "Netherlands Antillean Guilder", "symbol": "ƒ", "country": "Curaçao", "decimals": 2, "locale": "nl_CW"},
    {"code": "XCD", "name": "East Caribbean Dollar", "symbol": "EC$", "country": "Eastern Caribbean", "decimals": 2, "locale": "en_AG"},
    {"code": "FKP", "name": "Falkland Islands Pound", "symbol": "£", "country": "Falkland Islands", "decimals": 2, "locale": "en_FK"},
    {"code": "GIP", "name": "Gibraltar Pound", "symbol": "£", "country": "Gibraltar", "decimals": 2, "locale": "en_GI"},
    {"code": "SHP", "name": "Saint Helena Pound", "symbol": "£", "country": "Saint Helena", "decimals": 2, "locale": "en_SH"},
    {"code": "SZL", "name": "Swazi Lilangeni", "symbol": "L", "country": "Eswatini", "decimals": 2, "locale": "en_SZ"},
    {"code": "LSL", "name": "Lesotho Loti", "symbol": "L", "country": "Lesotho", "decimals": 2, "locale": "en_LS"},
    {"code": "STN", "name": "São Tomé & Príncipe Dobra", "symbol": "Db", "country": "São Tomé and Príncipe", "decimals": 2, "locale": "pt_ST"},
    {"code": "MRU", "name": "Mauritanian Ouguiya", "symbol": "UM", "country": "Mauritania", "decimals": 2, "locale": "fr_MR"},
    {"code": "HTG", "name": "Haitian Gourde", "symbol": "G", "country": "Haiti", "decimals": 2, "locale": "fr_HT"},
    {"code": "CUP", "name": "Cuban Peso", "symbol": "$", "country": "Cuba", "decimals": 2, "locale": "es_CU"},
    {"code": "VES", "name": "Venezuelan Bolívar", "symbol": "Bs.S", "country": "Venezuela", "decimals": 2, "locale": "es_VE"},
]

# Deduplicate while preserving order (e.g., PYG appeared twice above).
_seen = set()
CURRENCIES = []
for _c in CURRENCY_LIST:
    if _c["code"] not in _seen:
        _seen.add(_c["code"])
        CURRENCIES.append(_c)

CURRENCY_MAP = {c["code"]: c for c in CURRENCIES}

# Suffix-positioned symbols (match common international invoice conventions)
_SUFFIX_CODES = {
    "EUR": False,  # We use prefix € for English invoices (e.g. €1,250.00)
    "SEK": True,
    "NOK": True,
    "DKK": True,
    "ISK": True,
    "PLN": True,
    "CZK": True,
    "HUF": True,
    "RON": True,
    "BGN": True,
    "RSD": True,
    "VND": True,
    "UZS": True,
    "KGS": True,
    "MKD": True,
    "RUB": True,
    "UAH": True,
}

# Codes that read best with a thin/regular space between symbol and digits
_SPACE_CODES = {
    "AED", "SAR", "QAR", "KWD", "BHD", "OMR", "JOD", "TND", "IQD", "LYD",
    "CHF", "RM", "Rs", "KSh", "TSh", "USh", "FRw", "CFA", "FCFA", "MAD", "DZD",
    "SCR", "MVR", "LKR", "MYR", "ZAR", "PKR", "EGP", "PEN", "PLN", "CZK", "HUF",
    "RON", "BGN", "SEK", "NOK", "DKK", "ISK", "RSD", "MKD", "UZS", "KGS", "KZT",
    "BYN", "BAM", "ALL", "MDL", "BWP", "ZMW", "MWK", "MZN", "AOA", "SDG", "LBP",
    "SYP", "VES", "STN", "MRU", "CVE", "FJD", "PGK", "SBD", "VUV", "WST", "TOP",
    "TMT", "TJS", "XOF", "XAF", "XPF", "GNF", "DJF", "BIF", "KMF", "MGA", "GMD",
    "SLL", "SOS", "HTG", "AWG", "ANG", "Nu.", "Bs.", "Bs.S", "din.", "Sh.So.",
    "Ar", "Br", "Db", "Esc", "FG", "Fdj", "FBu", "K", "Kz", "L", "Le", "MK",
    "MT", "P", "Q", "SM", "T", "UM", "VT", "ZK", "kr", "lei", "zł", "Kč", "Ft",
    "лв", "ден", "сом", "₫",
}


def normalize_currency(code, fallback="INR"):
    """Return a valid uppercase ISO 4217 currency code."""
    candidate = str(code or "").strip().upper()
    if candidate in CURRENCY_MAP:
        return candidate
    fb = str(fallback or "INR").strip().upper()
    return fb if fb in CURRENCY_MAP else "INR"


def get_currency_info(code, fallback="INR"):
    """Return metadata dict for the given ISO 4217 currency code."""
    normalized = normalize_currency(code, fallback=fallback)
    return CURRENCY_MAP[normalized]


def get_currency_symbol(code):
    """Derive display symbol dynamically from ISO 4217 code."""
    return get_currency_info(code)["symbol"]


def get_currency_decimals(code):
    """Return ISO 4217 minor unit decimal precision (0, 2, or 3)."""
    return int(get_currency_info(code)["decimals"])


def quantizer(code):
    """Return Decimal quantize exponent for the currency's decimal precision."""
    decimals = get_currency_decimals(code)
    if decimals == 0:
        return Decimal("1")
    return Decimal("1." + ("0" * decimals))


def money(value, currency_code="INR"):
    """Round a numeric value accurately to the currency's decimal precision."""
    q = quantizer(currency_code)
    try:
        return Decimal(str(value)).quantize(q, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError, TypeError):
        return Decimal("0").quantize(q)


def _group_indian(int_part):
    if len(int_part) <= 3:
        return int_part
    last3 = int_part[-3:]
    rest = int_part[:-3]
    groups = []
    while len(rest) > 2:
        groups.append(rest[-2:])
        rest = rest[:-2]
    if rest:
        groups.append(rest)
    groups.reverse()
    return ",".join(groups) + "," + last3


def _format_number(dec_val, currency_code):
    decimals = get_currency_decimals(currency_code)
    neg = dec_val < 0
    abs_val = abs(dec_val)
    raw = f"{abs_val:.{decimals}f}"
    if "." in raw:
        int_part, frac_part = raw.split(".", 1)
    else:
        int_part, frac_part = raw, ""

    if currency_code == "INR":
        grouped = _group_indian(int_part)
    else:
        grouped = f"{int(int_part):,}"

    number_str = f"{grouped}.{frac_part}" if decimals > 0 else grouped
    return neg, number_str


def format_currency(value, currency_code="INR"):
    """Format an amount using the currency's symbol, position, grouping, and precision."""
    info = get_currency_info(currency_code)
    code = info["code"]
    symbol = info["symbol"]
    dec = money(value, code)
    neg, number_str = _format_number(dec, code)

    suffix = _SUFFIX_CODES.get(code, False)
    sep = "\u00a0" if (code in _SPACE_CODES or symbol in _SPACE_CODES) else ""
    sign = "-" if neg else ""

    if suffix:
        return f"{sign}{number_str}{sep}{symbol}"
    return f"{sign}{symbol}{sep}{number_str}"
