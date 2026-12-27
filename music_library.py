
import os
import json
import hashlib
import uuid

from pathlib import Path, PureWindowsPath

from generi import guess, names_in
from percorsi import DATA_DIR
from mutagen import File as MutagenFile

from ai_analyzer import ANALYSIS_VERSION, MAX_DRIFT


SUPPORTED_FORMATS = (
    ".mp3",
    ".wav",
    ".flac",
    ".m4a",
    ".ogg",
    ".aiff",
    ".aif"
)

STEM_NAMES = (
    "vocals",
    "drums",
    "bass",
    "other"
)
STEM_FOLDER = "separated_stems"



class MusicLibrary:

    def __init__(self, database_path=DATA_DIR / "music_library.json"):
        self.database_path = Path(database_path)
        self._stem_cache = {}
        # Cartelle degli stem: la prima è quella dove si salvano i nuovi.
        self.stem_roots = [(DATA_DIR / STEM_FOLDER).resolve()]

        self.tracks = {}
        # id -> {"name", "parent" (id o None), "tracks" (elenco di id)}
        self.playlists = {}

        self.load_database()

        if self.fill_genres():
            self.save_database()

    # --------------------------------------------------
    # DATABASE
    # --------------------------------------------------

    def load_database(self):
        if not self.database_path.exists():
            self.tracks = {}
            return

        try:
            with open(
                self.database_path,
                "r",
                encoding="utf-8"
            ) as file:
                data = json.load(file)

            self.tracks = data.get("tracks", {})
            self.playlists = data.get("playlists", {})

        except (json.JSONDecodeError, OSError):
            self.tracks = {}

    def save_database(self):
        self.database_path.parent.mkdir(
            parents=True,
            exist_ok=True
        )

        temporary_path = self.database_path.with_suffix(
            self.database_path.suffix + ".tmp"
        )

        data = {
            "tracks": self.tracks,
            "playlists": self.playlists
        }

        with open(
            temporary_path,
            "w",
            encoding="utf-8"
        ) as file:
            json.dump(
                data,
                file,
                indent=4,
                ensure_ascii=False
            )

        os.replace(
            temporary_path,
            self.database_path
        )

    # --------------------------------------------------
    # IDENTIFICAZIONE BRANI
    # --------------------------------------------------

    @staticmethod
    def get_file_id(file_path):
        path = Path(file_path).resolve()

        if not path.exists():
            raise FileNotFoundError(
                f"File non trovato: {path}"
            )

        stat = path.stat()

        identifier = (
            str(path)
            + str(stat.st_size)
            + str(stat.st_mtime_ns)
        )

        return hashlib.sha256(
            identifier.encode("utf-8")
        ).hexdigest()

    # --------------------------------------------------
    # METADATI
    # --------------------------------------------------

    @staticmethod
    def read_metadata(file_path):
        path = Path(file_path)

        metadata = {
            "title": path.stem,
            "artist": "Sconosciuto",
            "album": "Sconosciuto",
            "genre": "",
            "duration": 0.0
        }

        try:
            audio = MutagenFile(str(path))

            if audio is None:
                return metadata

            if audio.info:
                metadata["duration"] = float(
                    getattr(audio.info, "length", 0.0)
                )

            tags = audio.tags

            if tags:
                title = (
                    tags.get("title")
                    or tags.get("\xa9nam")
                )

                artist = (
                    tags.get("artist")
                    or tags.get("TPE1")
                    or tags.get("\xa9ART")
                )

                album = (
                    tags.get("album")
                    or tags.get("TALB")
                    or tags.get("\xa9alb")
                )

                genre = (
                    tags.get("genre")
                    or tags.get("TCON")
                    or tags.get("\xa9gen")
                )

                if genre:
                    metadata["genre"] = str(
                        genre[0] if isinstance(genre, list) else genre
                    )

                if title:
                    metadata["title"] = str(title[0] if isinstance(title, list) else title)

                if artist:
                    metadata["artist"] = str(artist[0] if isinstance(artist, list) else artist)

                if album:
                    metadata["album"] = str(album[0] if isinstance(album, list) else album)

        except Exception:
            pass

        return metadata

    # --------------------------------------------------
    # AGGIUNTA BRANI
    # --------------------------------------------------

    def add_track(self, file_path):
        path = Path(file_path).resolve()

        if not path.is_file():
            return None

        if path.suffix.lower() not in SUPPORTED_FORMATS:
            return None

        try:
            track_id = self.get_file_id(path)
        except OSError:
            return None

        if track_id in self.tracks:
            return self.tracks[track_id]

        metadata = self.read_metadata(path)

        track = {
            "id": track_id,
            "path": str(path),

            "title": metadata["title"],
            "artist": metadata["artist"],
            "album": metadata["album"],
            "duration": metadata["duration"],
            "genre_tag": metadata["genre"],

            "analyzed": False,
            "analysis": None,

            "stems_separated": False,
            "stems": {
                name: None
                for name in STEM_NAMES
            }
        }

        self.tracks[track_id] = track
        self.fill_genres([track])

        self.save_database()

        return track

    def add_files(self, file_paths):
        added = []

        for file_path in file_paths:
            track = self.add_track(file_path)

            if track is not None:
                added.append(track)

        return added

    def add_folder(self, folder_path):
        folder = Path(folder_path)

        if not folder.exists():
            return []

        added = []

        for path in folder.rglob("*"):
            if (
                path.is_file()
                and path.suffix.lower() in SUPPORTED_FORMATS
            ):
                track = self.add_track(path)

                if track is not None:
                    added.append(track)

        return added

    # --------------------------------------------------
    # ANALISI MUSICALE
    # --------------------------------------------------

    def update_analysis(self, track_id, analysis):
        if track_id not in self.tracks:
            return False

        self.tracks[track_id]["analysis"] = analysis
        self.tracks[track_id]["analyzed"] = True

        self.save_database()

        return True

    def tracks_without_notes(self):
        """
        Brani analizzati prima che si salvassero le note suonate, con i
        file da cui ricavarle: [(id, percorsi)].
        """
        found = []

        for track in self.tracks.values():
            analysis = track.get("analysis")

            if not analysis or "notes" in analysis:
                continue
            if self.has_stems(track["id"]):
                stems = self.get_stems(track["id"])
                found.append((track["id"], [stems["bass"], stems["other"]]))
            elif Path(track.get("path", "")).is_file():
                found.append((track["id"], [track["path"]]))

        return found

    def update_notes(self, notes):
        """Salva le note di più brani: {id: profilo}."""
        for track_id, profile in notes.items():
            if (self.tracks.get(track_id) or {}).get("analysis"):
                self.tracks[track_id]["analysis"]["notes"] = profile

        self.save_database()

    def get_unanalyzed_tracks(self):
        return [
            track
            for track in self.tracks.values()
            if self.needs_analysis(track) and self.is_playable(track)
        ]

    def needs_analysis(self, track):
        """
        Vero se manca l'analisi, è di una versione vecchia o è stata fatta
        prima degli stem (che dicono dove si canta).
        """
        analysis = track.get("analysis") or {}

        grid = analysis.get("grid") or {}

        return (
            not track.get("analyzed", False)
            # Tempo irregolare, letto prima che si sapesse seguirlo.
            or ("tracked" not in grid and (
                grid.get("stable") is False
                or grid.get("drift", 0.0) >= MAX_DRIFT
            ))
            or analysis.get("version", 1) < ANALYSIS_VERSION
            or (
                not analysis.get("vocals_known")
                and self.has_stems(track["id"])
            )
        )

    def is_playable(self, track):
        """Vero se esiste il file originale oppure i suoi quattro stem."""
        return (
            Path(track.get("path", "")).is_file()
            or self.has_stems(track["id"])
        )

    def get_playable_tracks(self):
        return [t for t in self.tracks.values() if self.is_playable(t)]

    # --------------------------------------------------
    # GESTIONE STEM
    # --------------------------------------------------

    def update_stems(self, track_id, stems):
        """
        Salva i percorsi dei quattro stem.
        """

        if track_id not in self.tracks:
            return False

        if not isinstance(stems, dict):
            return False

        missing = [
            name
            for name in STEM_NAMES
            if not stems.get(name)
        ]

        if missing:
            return False

        for name in STEM_NAMES:
            path = Path(stems[name])

            if not path.is_file():
                return False

        self.tracks[track_id]["stems"] = {
            name: str(Path(stems[name]).resolve())
            for name in STEM_NAMES
        }

        self.tracks[track_id]["stems_separated"] = True

        self.save_database()

        return True

    def use_stem_roots(self, roots):
        """La prima diventa quella attuale; le altre restano conosciute."""
        self.stem_roots = list(dict.fromkeys(
            [Path(root).resolve() for root in roots]
            + [(DATA_DIR / STEM_FOLDER).resolve()]
        ))
        self._stem_cache.clear()

    def _stored_in(self, track_id, root):
        """Vero se in libreria c'è scritto che i suoi stem stanno lì."""
        stems = (self.tracks.get(track_id) or {}).get("stems")
        return isinstance(stems, dict) and any(
            path and root in Path(path).parents for path in stems.values()
        )

    def uses_stem_root(self, root):
        return any(self._stored_in(i, root) for i in self.tracks)

    def stems_offline(self, track_id):
        """Gli stem ci sono, ma su un disco che ora non è collegato."""
        return not self.has_stems(track_id) and any(
            self._stored_in(track_id, root)
            for root in self.stem_roots if not root.is_dir()
        )

    def stems_to_move(self, here=None):
        """
        Per ogni brano con gli stem in un'altra cartella dell'app:
        {file attuale: file nella cartella "here"}.
        """
        here = here or self.stem_roots[0]
        others = [root for root in self.stem_roots if root != here]
        moves, seen = [], set()

        for track_id in self.tracks:
            pairs = {}

            for path in map(Path, (self.get_stems(track_id) or {}).values()):
                root = next((r for r in others if r in path.parents), None)
                if root and path not in seen:
                    pairs[path] = here / path.relative_to(root)

            if pairs:
                seen |= set(pairs)
                moves.append(pairs)

        return moves

    def stems_moved(self, moved):
        """Segna i percorsi nuovi; restituisce i file che non usa nessuno."""
        used = set()

        for track_id, track in self.tracks.items():
            stems = {
                name: moved.get(Path(path), Path(path))
                for name, path in (self.get_stems(track_id) or {}).items()
            }
            used |= set(stems.values())

            if any(path in moved for path in map(
                Path, (self.get_stems(track_id) or {}).values()
            )):
                track["stems"] = {n: str(p) for n, p in stems.items()}
                self._stem_cache.pop(track_id, None)

        self.save_database()
        return set(moved.values()) - used

    def get_stems(self, track_id):
        track = self.tracks.get(track_id)

        if not track:
            return None

        stems = track.get("stems")

        if not isinstance(stems, dict):
            return None

        cached = self._stem_cache.get(track_id)

        if cached and all(Path(p).is_file() for p in cached.values()):
            return dict(cached)

        found = {}

        for name in STEM_NAMES:
            if not stems.get(name):
                return None

            path = Path(stems[name])

            if not path.is_file():
                # Cartella spostata o copiata su un altro PC: cerca gli
                # stessi stem dentro la cartella attuale del programma.
                parts = PureWindowsPath(stems[name]).parts

                if STEM_FOLDER not in parts:
                    return None

                inside = parts[parts.index(STEM_FOLDER) + 1:]
                path = next((
                    root.joinpath(*inside) for root in self.stem_roots
                    if root.joinpath(*inside).is_file()
                ), None)

                if not path:
                    return None

            found[name] = str(path)

        self._stem_cache[track_id] = found
        return dict(found)

    def has_stems(self, track_id):
        return self.get_stems(track_id) is not None

    def remove_stems(self, track_id):
        if track_id not in self.tracks:
            return False

        self.tracks[track_id]["stems"] = {
            name: None
            for name in STEM_NAMES
        }

        self.tracks[track_id]["stems_separated"] = False

        self.save_database()

        return True

    def get_tracks_with_stems(self):
        return [
            track
            for track in self.tracks.values()
            if self.has_stems(track["id"])
        ]

    # --------------------------------------------------
    # PLAYLIST
    # --------------------------------------------------

    def _name_taken(self, name, ignore=None):
        return any(
            item["name"].casefold() == name.casefold()
            for key, item in self.playlists.items() if key != ignore
        )

    def create_playlist(self, name, parent=None):
        """Restituisce l'id, o None se il nome è vuoto o già usato."""
        name = " ".join(str(name).split())

        if not name or self._name_taken(name):
            return None

        playlist_id = uuid.uuid4().hex
        self.playlists[playlist_id] = {
            "name": name,
            "parent": parent if parent in self.playlists else None,
            "tracks": []
        }
        self.save_database()
        return playlist_id

    def rename_playlist(self, playlist_id, name):
        name = " ".join(str(name).split())

        if (
            playlist_id not in self.playlists or not name
            or self._name_taken(name, ignore=playlist_id)
        ):
            return False

        self.playlists[playlist_id]["name"] = name
        self.save_database()
        return True

    def delete_playlist(self, playlist_id):
        """
        Elimina una playlist e le sue sottocartelle; i brani restano in
        libreria. Restituisce gli id eliminati.
        """
        removed = self.playlist_family(playlist_id)

        for item in removed:
            del self.playlists[item]

        if removed:
            self.save_database()

        return removed

    def child_playlists(self, parent=None):
        return sorted(
            (
                key for key, item in self.playlists.items()
                if item.get("parent") == parent
            ),
            key=lambda key: self.playlists[key]["name"].casefold()
        )

    def playlist_family(self, playlist_id):
        """La playlist seguita da tutte le sue sottocartelle."""
        if playlist_id not in self.playlists:
            return []

        family = [playlist_id]

        for item in family:
            family += [
                c for c in self.child_playlists(item) if c not in family
            ]

        return family

    def playlist_name(self, playlist_id):
        return self.playlists.get(playlist_id, {}).get("name", "")

    def playlist_path(self, playlist_id):
        names = []

        while playlist_id in self.playlists and len(names) < 20:
            names.insert(0, self.playlist_name(playlist_id))
            playlist_id = self.playlists[playlist_id].get("parent")

        return " / ".join(names)

    def playlist_tracks(self, playlist_id):
        """Brani della playlist e delle sottocartelle, senza doppioni."""
        ids = dict.fromkeys(
            track_id for item in self.playlist_family(playlist_id)
            for track_id in self.playlists[item]["tracks"]
        )
        return [self.tracks[i] for i in ids if i in self.tracks]

    def add_to_playlist(self, playlist_id, track_ids):
        """Restituisce quanti brani sono stati aggiunti."""
        if playlist_id not in self.playlists:
            return 0

        current = self.playlists[playlist_id]["tracks"]
        new = [
            i for i in dict.fromkeys(track_ids)
            if i in self.tracks and i not in current
        ]
        current += new

        if new:
            self.save_database()

        return len(new)

    def remove_from_playlist(self, playlist_id, track_ids):
        if playlist_id not in self.playlists:
            return 0

        current = self.playlists[playlist_id]["tracks"]
        kept = [i for i in current if i not in set(track_ids)]
        removed = len(current) - len(kept)

        if removed:
            self.playlists[playlist_id]["tracks"] = kept
            self.save_database()

        return removed

    # --------------------------------------------------
    # RICERCA E RECUPERO
    # --------------------------------------------------

    def get_all_tracks(self):
        return list(self.tracks.values())

    def get_track(self, track_id):
        return self.tracks.get(track_id)

    # --------------------------------------------------
    # GENERE
    # --------------------------------------------------

    def fill_genres(self, tracks=None):
        """
        Ricava il genere dove non l'ha scelto l'utente. Vero se è cambiato
        qualcosa.
        """
        changed = False
        # Le correzioni valgono anche per gli altri brani dell'artista.
        learned = {}

        for track in self.tracks.values():
            if track.get("genre_by") == "user" and track.get("genre"):
                for name in names_in(track)[:1]:
                    learned[name] = track["genre"]

        for track in (
            self.tracks.values() if tracks is None else tracks
        ):
            if track.get("genre_by") == "user":
                continue
            if "genre_tag" not in track:
                track["genre_tag"] = (
                    self.read_metadata(track["path"])["genre"]
                    if Path(track.get("path", "")).is_file() else ""
                )
                changed = True

            genre = guess(track, learned)

            if track.get("genre") != genre:
                track["genre"] = genre
                changed = True

        return changed

    def set_genre(self, track_ids, genre):
        """Genere scelto dall'utente; None = torna a quello ricavato."""
        for track_id in track_ids:
            track = self.tracks.get(track_id)

            if track and genre is None:
                track.pop("genre_by", None)
            elif track:
                track["genre"], track["genre_by"] = genre, "user"

        self.fill_genres()
        self.save_database()

    def search(self, query):
        query = query.lower().strip()

        if not query:
            return self.get_all_tracks()

        results = []

        for track in self.tracks.values():
            searchable = " ".join([
                str(track.get("title", "")),
                str(track.get("artist", "")),
                str(track.get("album", "")),
                str(track.get("genre", "")),
                str(track.get("path", ""))
            ]).lower()

            if query in searchable:
                results.append(track)

        return results

    # --------------------------------------------------
    # RIMOZIONE
    # --------------------------------------------------

    def stem_files(self, track_ids):
        """
        File degli stem di questi brani, solo quelli nelle cartelle del
        programma e che nessun altro brano sta usando.
        """
        chosen = set(track_ids)
        roots = set(self.stem_roots)
        files, used = set(), set()

        for track_id in self.tracks:
            paths = {
                Path(path).resolve()
                for path in (self.get_stems(track_id) or {}).values()
            }
            if track_id in chosen:
                files |= {path for path in paths if roots & set(path.parents)}
            else:
                used |= paths

        return files - used

    def delete_stem_files(self, files):
        """Cancella gli stem e le cartelle rimaste vuote; quanti falliti."""
        roots = set(self.stem_roots)
        failed = 0

        for path in files:
            try:
                path.unlink()
            except FileNotFoundError:
                pass
            except OSError:
                failed += 1

        for folder in {path.parent for path in files}:
            while roots & set(folder.parents):
                try:
                    folder.rmdir()
                except OSError:
                    # Dentro c'è ancora qualcosa: non si tocca.
                    break
                folder = folder.parent

        return failed

    def remove_tracks(self, track_ids):
        """Toglie i brani dalla libreria; i file musicali non si toccano."""
        removed = [i for i in dict.fromkeys(track_ids) if i in self.tracks]

        for track_id in removed:
            del self.tracks[track_id]
            self._stem_cache.pop(track_id, None)

        for playlist in self.playlists.values():
            playlist["tracks"] = [
                i for i in playlist["tracks"] if i in self.tracks
            ]

        if removed:
            self.save_database()

        return removed

    def remove_track(self, track_id):
        return bool(self.remove_tracks([track_id]))

    def clear_library(self):
        self.tracks.clear()

        for playlist in self.playlists.values():
            playlist["tracks"] = []

        self.save_database()
