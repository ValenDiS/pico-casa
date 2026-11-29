# nucleo.py - WiFi, Telegram, /update y autorreparación. Se actualiza con /update.
# Lo carga main.py (el arranque mínimo, que no se toca). Si una versión nueva de este
# archivo no logra hablar con Telegram, main.py vuelve sola a la anterior.
#
# Comandos propios: /update  /rollback  /reset  /salud  /ayuda
# El resto de los comandos se los pasa a app.py
#
# Autorreparación: se reinicia si el loop se traba más de 30 s (watchdog), si Telegram
# falla ~2 min seguidos, si el WiFi no vuelve en ~3 intentos, y una vez por día a las 5.
# Al volver avisa el motivo.

import network, time, gc, os, machine, ntptime
import config as C
try:
    import requests
except ImportError:
    import urequests as requests

TG_CADA = 3
TIMEOUT = 6           # seg máximos por pedido HTTP (menos que el watchdog)
TG_FALLOS_MAX = 40    # pedidos a Telegram fallidos seguidos (~2 min) antes de reiniciarse
WIFI_FALLOS_MAX = 3   # intentos de reconexión fallidos (~1,5 min) antes de reiniciarse
WIFI_ARRANQUE_MAX = 10  # intentos de conexión al arrancar antes de reiniciarse
HORA_REINICIO = 5     # reinicio diario preventivo (libera la memoria fragmentada)
TRABA_MS = 30000      # sin señales de vida por este tiempo = trabado: el watchdog reinicia
MOTIVO = "reinicio.txt"
PRUEBA = "prueba.txt"   # existe mientras un nucleo.py nuevo no confirmó que anda
TG = "https://api.telegram.org/bot" + C.TG_TOKEN
wlan = network.WLAN(network.STA_IF)
offset = 0
wdt = None
timer = None
ult_vida = time.ticks_ms()
arranque = time.time()
tg_fallos = 0
wifi_fallos = 0
ult_error = ""


def alimentar():
    # señal de vida: el watchdog de hardware corta a los 8 s, que no alcanzan para
    # algunas conexiones lentas; un timer lo alimenta mientras haya señales de vida
    # en los últimos 30 s, y si el programa se traba de verdad, deja de alimentarlo
    global ult_vida
    ult_vida = time.ticks_ms()
    if wdt:
        wdt.feed()

def _perro(t):                    # corre en interrupción, cada 1 s
    if wdt and time.ticks_diff(time.ticks_ms(), ult_vida) < TRABA_MS:
        wdt.feed()

def arrancar_perro(w):
    global wdt, timer
    wdt = w
    alimentar()
    try:
        timer = machine.Timer(period=1000, mode=machine.Timer.PERIODIC, callback=_perro, hard=True)
    except TypeError:             # firmware sin hard=: igual sirve como soft IRQ
        timer = machine.Timer(period=1000, mode=machine.Timer.PERIODIC, callback=_perro)

def http(metodo, url, **kw):
    alimentar()
    try:
        return requests.request(metodo, url, timeout=TIMEOUT, **kw)
    except TypeError:                     # requests viejo sin timeout
        return requests.request(metodo, url, **kw)

def existe(f):
    try:
        os.stat(f)
        return True
    except OSError:
        return False

def borrar(f):
    try:
        os.remove(f)
    except OSError:
        pass


# ---------- red ----------
def wifi():
    if wlan.isconnected():
        return True
    wlan.active(True)
    try:
        wlan.disconnect()             # limpia un intento anterior trabado
    except Exception:
        pass
    wlan.connect(C.WIFI_SSID, C.WIFI_PASS)
    for _ in range(30):
        alimentar()
        if wlan.isconnected():
            print("WiFi OK:", wlan.ifconfig()[0])
            return True
        time.sleep(1)
    print("WiFi: no conecta")
    return False


# ---------- Telegram ----------
def send(txt):
    try:
        r = http("POST", TG + "/sendMessage",
                 json={"chat_id": C.TG_CHAT_ID, "text": txt})
        r.close()
    except Exception as e:
        print("send:", e)
    gc.collect()

def leer(off):
    r = http("GET", TG + "/getUpdates?timeout=0&offset=%d" % off)
    try:
        return r.json().get("result", [])
    finally:
        r.close()
        gc.collect()

def comandos():
    global offset
    cmds = []
    for u in leer(offset):
        offset = u["update_id"] + 1
        m = u.get("message") or {}
        if m.get("chat", {}).get("id") == C.TG_CHAT_ID:
            cmds.append((m.get("text") or "").strip().lower())
    return cmds


# ---------- reinicios ----------
def anotar_motivo(txt):
    # se guarda en la memoria flash para avisarlo después de reiniciar
    try:
        t = time.localtime(time.time() - 3 * 3600)
        with open(MOTIVO, "w") as f:
            f.write("%02d/%02d %02d:%02d %s" % (t[2], t[1], t[3], t[4], txt))
    except Exception:
        pass

def reiniciar(txt, motivo="pedido"):
    anotar_motivo(motivo)
    if txt:
        send(txt)
    try:
        leer(offset)          # marca como leído el comando antes de reiniciar
    except Exception:
        pass
    time.sleep(1)
    machine.reset()

def autorreinicio(motivo):
    # sin avisar antes (seguramente no hay red); avisa al volver
    anotar_motivo(motivo)
    time.sleep(1)
    machine.reset()

def avisar_reinicio():
    try:
        with open(MOTIVO) as f:
            m = f.read()
        os.remove(MOTIVO)
    except OSError:
        m = ""
        if machine.reset_cause() == machine.WDT_RESET:
            m = "el programa se trabó y lo reinició el watchdog"
    if m and "pedido" not in m and "diario" not in m:
        send("Me reinicié: " + m)

def confirmar_nucleo():
    # primera charla con Telegram de un nucleo.py recién instalado: queda confirmado
    if existe(PRUEBA):
        borrar(PRUEBA)
        send("Núcleo nuevo funcionando")

def salud():
    gc.collect()
    seg = time.time() - arranque
    try:
        rssi = "%d dBm" % wlan.status("rssi")
    except Exception:
        rssi = "?"
    return ("Memoria libre: %d KB\nWiFi: %s\nPrendida hace: %dd %dh %dm\n"
            "Fallos seguidos de Telegram: %d\nÚltimo error: %s") % (
        gc.mem_free() // 1024, rssi, seg // 86400, seg % 86400 // 3600, seg % 3600 // 60,
        tg_fallos, ult_error or "ninguno")


# ---------- actualización ----------
# Los archivos ya pesan más de 25 KB y, con la memoria fragmentada después de horas
# prendida, no entran enteros en RAM. Por eso /update solo compara versiones (con el
# sha de git, leyendo de a pedazos) y anota qué bajar; la descarga se hace al
# arrancar, con la memoria limpia, y se escribe al archivo de a 1 KB.
ACTUALIZAR = "actualizar.txt"
ARCHIVOS = ("app.py", "nucleo.py")

def _gh(url, raw=False):
    h = {"User-Agent": "pico", "Accept": "application/vnd.github.raw" if raw else "application/json"}
    if C.GH_TOKEN:
        h["Authorization"] = "Bearer " + C.GH_TOKEN
    return http("GET", url, headers=h)

def remoto():
    # {nombre: (sha, tamaño)} de los archivos en GitHub; el árbol pesa ~2 KB
    r = _gh("https://api.github.com/repos/%s/git/trees/%s" % (C.GH_REPO, C.GH_BRANCH))
    try:
        if r.status_code != 200:
            raise OSError("GitHub respondió %d" % r.status_code)
        arbol = r.json().get("tree", [])
    finally:
        r.close()
        gc.collect()
    return {x["path"]: (x["sha"], x.get("size", 0)) for x in arbol if x["path"] in ARCHIVOS}

def sha_local(nombre):
    # sha de git del archivo (el mismo que muestra GitHub), leyendo de a 1 KB
    try:
        import hashlib
        tam = os.stat(nombre)[6]
        h = hashlib.sha1(("blob %d\0" % tam).encode())
        with open(nombre, "rb") as f:
            while True:
                alimentar()
                c = f.read(1024)
                if not c:
                    break
                h.update(c)
        return "".join("%02x" % b for b in h.digest())
    except Exception:
        return ""                           # no se pudo calcular: se baja igual

def update():
    # /update: anota lo que cambió y devuelve la lista (vacía si está todo igual)
    cambios = [n for n, (sha, _t) in remoto().items() if sha != sha_local(n)]
    if cambios:
        with open(ACTUALIZAR, "w") as f:
            f.write(",".join(cambios))
    return cambios

def descargar(nombre, tam):
    # baja el archivo a nombre_new.py de a 1 KB, sin tenerlo entero en memoria
    base = nombre[:-3]
    r = _gh("https://api.github.com/repos/%s/contents/%s?ref=%s" % (C.GH_REPO, nombre, C.GH_BRANCH), True)
    n = 0
    try:
        if r.status_code != 200:
            return "%s: GitHub respondió %d" % (nombre, r.status_code)
        with open(base + "_new.py", "wb") as f:
            while True:
                alimentar()
                c = r.raw.read(1024)
                if not c:
                    break
                f.write(c)
                n += len(c)
    finally:
        r.close()
        gc.collect()
    if tam and n != tam:
        borrar(base + "_new.py")
        return "%s: bajaron %d de %d bytes, no lo instalé" % (nombre, n, tam)
    try:                                    # con la memoria limpia suele entrar
        with open(base + "_new.py") as f:
            compile(f.read(), nombre, "exec")
    except SyntaxError as e:
        borrar(base + "_new.py")
        return "%s: error de sintaxis, no lo instalé (%s)" % (nombre, e)
    except Exception:
        pass                                # sin memoria para chequear: si falla, hay vuelta atrás
    gc.collect()
    if existe(nombre):
        borrar(base + "_old.py")
        os.rename(nombre, base + "_old.py")
    os.rename(base + "_new.py", nombre)
    if nombre == "nucleo.py":
        with open(PRUEBA, "w") as f:       # main.py lo vigila en los próximos arranques
            f.write("0")
    return None

def actualizar_al_arrancar():
    # corre antes de cargar app.py, con la memoria recién arrancada
    if not existe(ACTUALIZAR):
        return
    with open(ACTUALIZAR) as f:
        nombres = [n for n in f.read().split(",") if n in ARCHIVOS]
    borrar(ACTUALIZAR)                      # una sola vez: si falla, no entra en un loop
    try:
        info = remoto()
    except Exception as e:
        send("No pude actualizar: %r" % e)
        return
    hechos, errores = [], []
    for n in nombres:
        try:
            err = descargar(n, info.get(n, ("", 0))[1])
        except Exception as e:
            err = "%s: %r" % (n, e)
        if err:
            errores.append(err)
        else:
            hechos.append(n)
    txt = "\n".join(errores)
    if hechos:
        txt = "Instalado: %s" % ", ".join(hechos) + ("\n" + txt if txt else "")
    send(txt or "No había nada para instalar")
    if "nucleo.py" in hechos:               # el núcleo nuevo arranca recién al reiniciar
        reiniciar("", "pedido")

def rollback(nombre):
    base = nombre[:-3]
    if not existe(base + "_old.py"):
        return "No hay versión anterior de " + nombre
    os.rename(nombre, base + "_tmp.py")
    os.rename(base + "_old.py", nombre)
    os.rename(base + "_tmp.py", base + "_old.py")
    return None


# ---------- loop ----------
def main(wdt_arranque=None):
    global offset, wdt, tg_fallos, wifi_fallos, ult_error
    if wdt_arranque:                        # el watchdog lo arranca main.py
        arrancar_perro(wdt_arranque)
    intentos = 0
    while not wifi():
        intentos += 1
        if intentos >= WIFI_ARRANQUE_MAX:
            autorreinicio("no se conectaba al WiFi al arrancar")
        for _ in range(5):
            alimentar()
            time.sleep(1)
    for _ in range(5):
        alimentar()
        try:
            ntptime.settime()
            break
        except Exception:
            time.sleep(2)

    # el reloj recién ahora tiene la hora real: antes de NTP arranca en 2021
    global arranque
    arranque = time.time()

    try:                                    # descarta mensajes viejos
        res = leer(-1)
        if res:
            offset = res[-1]["update_id"] + 1
    except Exception as e:
        print("tg init:", e)

    avisar_reinicio()
    actualizar_al_arrancar()
    if wdt is None:                         # main.py viejo, sin watchdog propio
        arrancar_perro(machine.WDT(timeout=8000))

    app = None
    try:
        import app as A
        A.alimentar = alimentar             # app.py lo llama antes de cada pedido largo
        A.setup(send)
        app = A
    except Exception as e:
        send("app.py no arranca: %r\nMandá /update con el arreglo o /rollback" % e)

    t_tg = 0
    fallando = False
    while True:
        alimentar()
        if not wlan.isconnected():
            if wifi():
                wifi_fallos = 0
            else:
                wifi_fallos += 1
                if wifi_fallos >= WIFI_FALLOS_MAX:
                    autorreinicio("el WiFi no volvía")

        t = time.localtime(time.time() - 3 * 3600)
        if t[0] >= 2025 and t[3] == HORA_REINICIO and time.time() - arranque > 3600:
            reiniciar("", "diario")

        if time.time() - t_tg >= TG_CADA:
            t_tg = time.time()
            try:
                cmds = comandos()
                tg_fallos = 0
                confirmar_nucleo()
            except Exception as e:
                print("tg:", e)
                ult_error = repr(e)
                cmds = []
                tg_fallos += 1
                if tg_fallos >= TG_FALLOS_MAX:
                    autorreinicio("Telegram falló %d veces seguidas (%s)" % (tg_fallos, ult_error))
            for c in cmds:
                if c.startswith("/update"):
                    try:
                        cambios = update()
                    except Exception as e:
                        cambios = None
                        send("No pude ver GitHub: %r" % e)
                    if cambios:
                        reiniciar("Para actualizar %s me reinicio y bajo los archivos" %
                                  ", ".join(cambios))
                    elif cambios is not None:
                        send("Ya estaba todo actualizado")
                elif c.startswith("/rollback"):
                    nombre = "nucleo.py" if "nucleo" in c else "app.py"
                    err = rollback(nombre)
                    if err:
                        send(err)
                    else:
                        reiniciar("Volví a la versión anterior de %s, reiniciando" % nombre)
                elif c.startswith("/reset"):
                    reiniciar("Reiniciando")
                elif c.startswith("/salud"):
                    send(salud())
                elif c.startswith("/ayuda"):
                    send("/pc  /tv  /estado  /boca  /log  /salud  /update  /rollback  "
                         "/rollback nucleo  /reset")
                elif app:
                    try:
                        resp = app.comando(c)
                        if resp:
                            send(resp)
                    except Exception as e:
                        send("Error en el comando: %r" % e)

        if app:
            try:
                app.tick()
                fallando = False
            except Exception as e:
                if not fallando:            # avisa una vez, no spamea
                    send("Error en app.py: %r" % e)
                    fallando = True
        time.sleep(0.5)
