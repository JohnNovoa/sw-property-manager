"""
One background thread that owns every SOLIDWORKS COM object.

COM objects belong to the thread that created them, so the SolidWorksAPI is
created on this thread and every job that touches SOLIDWORKS runs here. The
Tk thread only submits jobs and polls `poll()` from `after()`, so the window
stays responsive while files are read or saved.

A job is `fn(sw, progress)`: `sw` is the SolidWorksAPI, `progress(*args)`
sends a progress event back to the UI. Exactly one of `on_done(result)` /
`on_error(exception)` is called on the Tk thread when the job ends.
"""

import queue
import threading


class ComWorker:
    def __init__(self, api_factory):
        self._api_factory = api_factory
        self._jobs = queue.Queue()
        self._events = queue.Queue()
        self._pending = 0
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._run, name="solidworks-com", daemon=True)
        self._thread.start()

    @property
    def busy(self):
        with self._lock:
            return self._pending > 0

    def submit(self, fn, on_done=None, on_error=None, on_progress=None):
        with self._lock:
            self._pending += 1
        self._jobs.put((fn, on_done, on_error, on_progress))

    def poll(self):
        """Runs the callbacks of finished work. Call from the Tk thread only."""
        while True:
            try:
                kind, callback, payload = self._events.get_nowait()
            except queue.Empty:
                return
            if kind != "progress":
                with self._lock:
                    self._pending -= 1
            if callback is not None:
                try:
                    callback(*payload) if kind == "progress" else callback(payload)
                except Exception:
                    # Keep draining: a failing callback must not strand the events behind it.
                    import traceback
                    traceback.print_exc()

    def _run(self):
        import pythoncom
        import pywintypes

        pythoncom.CoInitialize()
        api = None
        while True:
            fn, on_done, on_error, on_progress = self._jobs.get()

            def progress(*args, _cb=on_progress):
                self._events.put(("progress", _cb, args))

            try:
                if api is None:
                    api = self._api_factory()
                result = fn(api, progress)
            except Exception as e:
                if isinstance(e, pywintypes.com_error):
                    api = None  # SOLIDWORKS may have been closed: reconnect on the next job
                self._events.put(("error", on_error, e))
            else:
                self._events.put(("done", on_done, result))
