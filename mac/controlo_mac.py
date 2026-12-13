"""Rato e teclado no Mac pelo CoreGraphics (ctypes, so biblioteca padrao), para o Painel dos PCs (07/12/2026).

So o servidor do painel chama isto (o kcu_ecra_mac.py confirma a chave e o endereco). Coordenadas chegam de 0 a 1
(fracao do ecra principal) e sao convertidas para pontos do macOS, por isso funciona em ecras Retina.
Precisa da permissao Acessibilidade para a app «KCU Ecra»; sem ela o macOS ignora os eventos (acessivel() diz se ha).
validar_rato / validar_teclado sao funcoes puras (testadas em qualquer sistema)."""
import ctypes
import ctypes.util

TIPOS_RATO = ("mover", "clicar", "duplo", "direito", "premir", "largar", "arrastar", "roda")
MODS = {"cmd": 0x100000, "shift": 0x20000, "alt": 0x80000, "ctrl": 0x40000}
# teclas especiais -> codigo virtual do macOS
TECLAS = {"enter": 36, "tab": 48, "espaco": 49, "apagar": 51, "esc": 53, "suprimir": 117, "esquerda": 123, "direita": 124,
          "baixo": 125, "cima": 126, "inicio": 115, "fim": 119, "pgcima": 116, "pgbaixo": 121,
          "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f7": 98, "f8": 100, "f9": 101, "f10": 109, "f11": 103, "f12": 111}
# letras e algarismos (teclado US) para atalhos como cmd+c
for _l, _c in zip("asdfhgzxcv bqweryt123465=97-80]ou[ip lj'k;\\,/nm.", range(0, 48)):
    if _l != " ":
        TECLAS.setdefault(_l, _c)


def _num(v, lo, hi):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError("valor inválido")
    return min(hi, max(lo, float(v)))


def validar_rato(d):
    """{"tipo", "x", "y", "dy"} -> dicionario limpo; ValueError se nao serve."""
    if not isinstance(d, dict) or d.get("tipo") not in TIPOS_RATO:
        raise ValueError("tipo inválido")
    r = {"tipo": d["tipo"], "x": _num(d.get("x", 0), 0, 1), "y": _num(d.get("y", 0), 0, 1)}
    if d["tipo"] == "roda":
        r["dy"] = int(_num(d.get("dy", 0), -50, 50))
        r["dx"] = int(_num(d.get("dx", 0), -50, 50))
    if d["tipo"] in ("premir", "largar", "arrastar"):  # 0 = esquerdo, 1 = direito (como o KCU Janelas: carregar e largar)
        r["botao"] = int(_num(d.get("botao", 0), 0, 1))
        r["cliques"] = int(_num(d.get("cliques", 1), 1, 3))
    return r


def validar_teclado(d):
    """{"texto": "..."} (ate 500 caracteres) ou {"tecla": "enter", "mods": ["cmd"]}."""
    if not isinstance(d, dict):
        raise ValueError("pedido inválido")
    if "texto" in d:
        t = d["texto"]
        if not isinstance(t, str) or not t or len(t) > 500:
            raise ValueError("texto inválido")
        return {"texto": t}
    tecla, mods = d.get("tecla"), d.get("mods") or []
    if not isinstance(tecla, str) or tecla.lower() not in TECLAS:
        raise ValueError("tecla inválida")
    if not isinstance(mods, list) or any(m not in MODS for m in mods):
        raise ValueError("modificador inválido")
    return {"tecla": tecla.lower(), "mods": sorted(set(mods))}


class _P(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]


class _R(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double), ("w", ctypes.c_double), ("h", ctypes.c_double)]


_cg = None


def _carregar():
    global _cg
    if _cg is None:
        cg = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
        cf = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreFoundation"))
        cg.CGMainDisplayID.restype = ctypes.c_uint32
        cg.CGDisplayBounds.restype, cg.CGDisplayBounds.argtypes = _R, [ctypes.c_uint32]
        cg.CGEventCreateMouseEvent.restype = ctypes.c_void_p
        cg.CGEventCreateMouseEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint32, _P, ctypes.c_uint32]
        cg.CGEventCreateScrollWheelEvent2.restype = ctypes.c_void_p
        cg.CGEventCreateScrollWheelEvent2.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_int32, ctypes.c_int32, ctypes.c_int32]
        cg.CGEventCreateKeyboardEvent.restype = ctypes.c_void_p
        cg.CGEventCreateKeyboardEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_bool]
        cg.CGEventKeyboardSetUnicodeString.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_uint16)]
        cg.CGEventSetFlags.argtypes = [ctypes.c_void_p, ctypes.c_uint64]
        cg.CGEventSetIntegerValueField.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int64]
        cg.CGEventPost.argtypes = [ctypes.c_uint32, ctypes.c_void_p]
        cg.AXIsProcessTrusted.restype = ctypes.c_bool
        cg.CGPreflightPostEventAccess.restype = ctypes.c_bool
        cg.CGRequestPostEventAccess.restype = ctypes.c_bool
        cf.CFRelease.argtypes = [ctypes.c_void_p]
        cg._cf = cf
        _cg = cg
    return _cg


def acessivel():
    try:
        cg = _carregar()
        return bool(cg.AXIsProcessTrusted() or cg.CGPreflightPostEventAccess())
    except Exception:
        return False


def pedir_acesso():
    """Mostra o pedido do macOS e poe a app na lista da Acessibilidade (o dono liga o interruptor)."""
    try:
        return bool(_carregar().CGRequestPostEventAccess())
    except Exception:
        return False


def _post(ev):
    cg = _carregar()
    cg.CGEventPost(0, ev)  # kCGHIDEventTap
    cg._cf.CFRelease(ev)


def _rato(tipo_ev, p, botao=0, cliques=1):
    cg = _carregar()
    ev = cg.CGEventCreateMouseEvent(None, tipo_ev, p, botao)
    if cliques > 1:
        cg.CGEventSetIntegerValueField(ev, 1, cliques)  # kCGMouseEventClickState
    _post(ev)


def rato(d):
    d = validar_rato(d)
    cg = _carregar()
    b = cg.CGDisplayBounds(cg.CGMainDisplayID())
    p = _P(b.x + d["x"] * b.w, b.y + d["y"] * b.h)
    t = d["tipo"]
    if t == "mover":
        _rato(5, p)
    elif t == "clicar":
        _rato(1, p); _rato(2, p)
    elif t == "duplo":
        _rato(1, p, cliques=2); _rato(2, p, cliques=2)  # o 1.o clique ja veio antes, como «clicar»
    elif t == "direito":
        _rato(3, p, 1); _rato(4, p, 1)
    elif t == "premir":
        _rato(3 if d["botao"] else 1, p, d["botao"], d["cliques"])
    elif t == "arrastar":
        _rato(7 if d["botao"] else 6, p, d["botao"])
    elif t == "largar":
        _rato(4 if d["botao"] else 2, p, d["botao"], d["cliques"])
    elif t == "roda":
        _rato(5, p)
        _post(cg.CGEventCreateScrollWheelEvent2(None, 1, 2, -d["dy"], -d["dx"], 0))  # linhas; positivo = descer/direita
    return d


def teclado(d):
    d = validar_teclado(d)
    cg = _carregar()
    if "texto" in d:
        for i in range(0, len(d["texto"]), 20):  # o macOS so aceita poucos caracteres por evento
            bocado = d["texto"][i:i + 20].encode("utf-16-le")
            n = len(bocado) // 2
            buf = (ctypes.c_uint16 * n).from_buffer_copy(bocado)
            for baixo in (True, False):
                ev = cg.CGEventCreateKeyboardEvent(None, 0, baixo)
                cg.CGEventKeyboardSetUnicodeString(ev, n, buf)
                _post(ev)
        return {"texto": len(d["texto"])}
    flags = 0
    for m in d["mods"]:
        flags |= MODS[m]
    for baixo in (True, False):
        ev = cg.CGEventCreateKeyboardEvent(None, TECLAS[d["tecla"]], baixo)
        if flags:
            cg.CGEventSetFlags(ev, flags)
        _post(ev)
    return d
