"""
Uscita audio: quali dispositivi ci sono, quale usare, e cosa fare quando
cambiano mentre la musica suona.

PortAudio legge l'elenco dei dispositivi una volta sola e resta su quello
aperto. Qui un thread controlla di continuo: se l'uscita sparisce, se in
Windows se ne sceglie un'altra o se il suono si blocca, riapre quella giusta
e la musica riprende da dov'era.
"""

import ctypes
import sys
import threading
import time

from collections import namedtuple

import sounddevice as sd

from sistema import LATENCY


# id: resta lo stesso dopo un riavvio; short: il nome che usa PortAudio.
Device = namedtuple("Device", "id name short")

CHECK_EVERY = 0.5          # secondi fra un controllo e l'altro
STALLED_AFTER = 2.0        # silenzio del dispositivo prima di riaprirlo
RETRY_AFTER = 5.0          # attesa dopo un'apertura non riuscita


if sys.platform == "win32":
    import winreg

    from ctypes import wintypes

    _RENDER = (
        r"SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio\Render"
    )
    # Nome della presa e nome della scheda, come li mostra Windows.
    _NAMES = (
        "{a45c254e-df1c-4efd-8020-67d146a850e0},2",
        "{b3f8fa53-0004-438e-9003-51a46e139bfc},6"
    )

    class _Caps(ctypes.Structure):
        _fields_ = [
            ("maker", wintypes.WORD), ("product", wintypes.WORD),
            ("version", wintypes.UINT), ("name", wintypes.WCHAR * 32),
            ("formats", wintypes.DWORD), ("channels", wintypes.WORD),
            ("reserved", wintypes.WORD), ("support", wintypes.DWORD)
        ]

    _winmm = ctypes.WinDLL("winmm")
    _message = _winmm.waveOutMessage
    _message.argtypes = [
        ctypes.c_void_p, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p
    ]
    _caps = _winmm.waveOutGetDevCapsW
    _caps.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]

    def _full_name(endpoint, short):
        try:
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                f"{_RENDER}\\{endpoint.split('.')[-1]}\\Properties"
            ) as key:
                socket, card = (
                    str(winreg.QueryValueEx(key, name)[0]) for name in _NAMES
                )
            return f"{socket} ({card})"
        except (OSError, ValueError):
            return short

    def list_outputs():
        """(dispositivi collegati adesso, id di quello scelto in Windows)."""
        found = []

        for index in range(_winmm.waveOutGetNumDevs()):
            caps = _Caps()
            if _caps(index, ctypes.byref(caps), ctypes.sizeof(caps)):
                continue
            size = wintypes.DWORD()
            _message(index, 0x812, ctypes.addressof(size), None)
            text = ctypes.create_unicode_buffer(size.value // 2 + 1)
            _message(index, 0x811, ctypes.addressof(text), size.value)
            found.append((index, Device(
                text.value or caps.name, _full_name(text.value, caps.name),
                caps.name
            )))

        first, flags = wintypes.DWORD(), wintypes.DWORD()
        failed = _message(
            ctypes.c_void_p(-1), 0x2015, ctypes.addressof(first),
            ctypes.addressof(flags)
        )
        default = None if failed else next(
            (device.id for index, device in found if index == first.value),
            None
        )
        devices = [device for _, device in found]
        return devices, default or (devices[0].id if devices else None)

    def _port(device, devices):
        """Numero di PortAudio per quel dispositivo."""
        api = next(
            a for a in sd.query_hostapis() if a["name"] == "MME"
        )
        ports = [
            (port, sd.query_devices(port)["name"]) for port in api["devices"]
            if sd.query_devices(port)["max_output_channels"] > 0
        ][1:]                      # il primo è "Sound Mapper"
        place = devices.index(device)

        if len(ports) == len(devices):
            return ports[place][0]
        same = [d for d in devices if d.short == device.short]
        named = [port for port, name in ports if name == device.short]
        return named[min(same.index(device), len(named) - 1)]

else:
    def list_outputs():
        """L'elenco letto da PortAudio quando ha aperto l'uscita."""
        devices = [
            Device(d["name"], d["name"], d["name"])
            for d in sd.query_devices() if d["max_output_channels"] > 0
        ]
        try:
            default = sd.query_devices(kind="output")["name"]
        except (sd.PortAudioError, ValueError):
            default = None
        return devices, default

    def _port(device, _devices):
        if device.id == list_outputs()[1]:
            return None            # quella del sistema

        return next(
            index for index, d in enumerate(sd.query_devices())
            if d["max_output_channels"] > 0 and d["name"] == device.id
        )


class AudioOutput:
    """Tiene aperta l'uscita giusta. "callback" riempie i blocchi audio."""

    def __init__(self, callback, notify, rate, block, channels, wanted=None):
        self.callback, self.notify = callback, notify
        self.shape = dict(
            samplerate=rate, blocksize=block, channels=channels,
            dtype="float32", latency=LATENCY
        )
        # Id scelto dall'utente; None: segue quello del sistema.
        self.wanted = wanted
        self.current = None
        self.devices = []
        self.stream = None
        self.error = None

        self._blocks = 0
        self._seen = (0, time.monotonic())
        self._pending = None
        self._failed = {}
        # L'uscita scelta che non si è aperta, e i dispositivi di allora:
        # riprovarci di continuo interromperebbe la musica.
        self._refused = None
        self._lost = False
        self._wake = threading.Event()
        self._closing = False

        try:
            self.devices, default = list_outputs()
            self._open(self._target(default))
        except Exception as error:
            # Ci riprova il controllo, con un'altra se serve.
            self.error = str(error)

        self._thread = threading.Thread(
            target=self._watch, name="uscita audio", daemon=True
        )
        self._thread.start()

    def choose(self, device_id):
        """Cambia uscita; None torna a seguire quella del sistema."""
        self.wanted = device_id
        self._failed.clear()
        self._refused = None
        self._wake.set()

    def name_of(self, device_id):
        return next(
            (d.name for d in self.devices if d.id == device_id), ""
        )

    def close(self):
        self._closing = True
        self._wake.set()
        self._thread.join(4)
        self._shut()

    # ---- da qui in poi lavora il thread ----

    def _fill(self, outdata, frames, time_info, status):
        self._blocks += 1
        self.callback(outdata, frames, time_info, status)

    def _target(self, default):
        """Quella scelta, se è collegata e funziona; altrimenti la solita."""
        ids = {device.id for device in self.devices}

        if self.wanted in ids and self._refused != (self.wanted, ids):
            return self.wanted
        return default

    def _open(self, target):
        if target is None:
            raise RuntimeError("nessun dispositivo audio collegato")

        device = next(d for d in self.devices if d.id == target)
        self.stream = sd.OutputStream(
            device=_port(device, self.devices), callback=self._fill,
            **self.shape
        )
        self.stream.start()
        self.current = target
        self.error = None
        self._seen = (self._blocks, time.monotonic())

    def _shut(self):
        stream, self.stream = self.stream, None

        if stream is None:
            return
        # Se il dispositivo non c'è più anche chiuderlo può dare errore.
        for step in (stream.abort, stream.close):
            try:
                step()
            except Exception:
                continue

    def _watch(self):
        while not self._closing:
            asked = self._wake.wait(CHECK_EVERY)
            self._wake.clear()

            if self._closing:
                return
            try:
                self._check(asked)
            except Exception as error:
                # Mai fermarsi: al prossimo giro si riprova.
                self.error = str(error)

    def _stalled(self):
        now = time.monotonic()

        if self._blocks != self._seen[0]:
            self._seen = (self._blocks, now)
        return now - self._seen[1] > STALLED_AFTER

    def _check(self, asked):
        self.devices, default = list_outputs()
        target = self._target(default)

        if target is None:
            # Non c'è più niente a cui collegarsi: si aspetta.
            if not self._lost:
                self._lost = True
                self._shut()
                self.current = None
                self.notify("lost", "")
            return

        stalled = self.stream is None or self._stalled()

        if target == self.current and not stalled:
            self._pending = None
            return

        now = time.monotonic()

        if not asked:
            if now - self._failed.get(target, float("-inf")) < RETRY_AFTER:
                return
            if self._pending != target:
                # Appena collegato può non essere pronto: un altro giro.
                self._pending = target
                return

        self._pending = None
        before, lost = self.current, self._lost
        self._shut()
        self.current = None

        try:
            # Rilegge i dispositivi: PortAudio lo fa solo ripartendo.
            while sd._initialized:
                sd._terminate()
            sd._initialize()
            self.devices, _ = list_outputs()
            self._open(target)
        except Exception as error:
            self._shut()
            self.error = str(error)
            self._failed[target] = time.monotonic()
            if target == self.wanted:
                self._refused = target, {d.id for d in self.devices}
            if asked or before:
                self.notify("error", self.name_of(target))
            return

        self._lost = False
        self._failed.pop(target, None)
        if asked or lost or before != target:
            self.notify("moved", self.name_of(target))
