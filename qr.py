from base64 import b64encode
from ctypes import CDLL, POINTER, Structure, c_char_p, c_int, c_ubyte


class QRCode(Structure):
    _fields_ = [("version", c_int), ("width", c_int), ("data", POINTER(c_ubyte))]


def qr_image(url):
    library = CDLL("libqrencode.so.4")
    encode = library.QRcode_encodeString8bit
    encode.argtypes = (c_char_p, c_int, c_int)
    encode.restype = POINTER(QRCode)
    free = library.QRcode_free
    free.argtypes = (POINTER(QRCode),)
    free.restype = None
    symbol = encode(url.encode("ascii"), 0, 1)
    if not symbol:
        raise OSError("Could not encode the pairing link.")
    try:
        qr = symbol.contents
        size = qr.width + 8
        modules = "".join(
            f"M{x+4},{y+4}h1v1h-1z"
            for y in range(qr.width)
            for x in range(qr.width)
            if qr.data[y * qr.width + x] & 1
        )
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" shape-rendering="crispEdges">'
            f'<rect width="{size}" height="{size}" fill="white"/><path d="{modules}"/></svg>'
        )
        return "data:image/svg+xml;base64," + b64encode(svg.encode()).decode()
    finally:
        free(symbol)
