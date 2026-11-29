# app.py TEMPORAL. El /update viejo no podía bajar el app.py completo (28 KB) por
# falta de memoria. Este archivo chico le permite instalar el núcleo nuevo, que baja
# los archivos de a 1 KB. Cuando en GitHub vuelve el app.py completo, este lo detecta
# solo y la Pico se reinicia para bajarlo. No hay que mandar nada.
import time

ult = 0

def alimentar():
    pass

def setup(send):
    global _send
    _send = send

def comando(cmd):
    if cmd.startswith("/"):
        return "Estoy terminando de actualizarme. En unos minutos vuelvo con todo."
    return None

def tick():
    global ult
    if time.time() - ult < 60:
        return
    ult = time.time()
    try:
        import nucleo as N
        sha = N.remoto().get("app.py", ("", 0))[0]
        if sha and sha != N.sha_local("app.py"):
            with open(N.ACTUALIZAR, "w") as f:
                f.write("app.py")
            N.reiniciar("Bajando el app.py completo, me reinicio", "pedido")
    except Exception as e:
        print("app temporal:", e)
