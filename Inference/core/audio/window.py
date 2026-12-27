"""Bounded per-attempt PCM window. Never splice audio across capture gaps."""
import time
from core.outbox import write

_CONT_TOLERANCE_SEC = 0.15  # Tolerate integer `relative_ts` rounding & 30ms VAD frame alignment


def append_audio(session, pcm, rate, start):
    def persist(db, pcm=pcm, start=start):
        end = start + len(pcm) / (rate * 2)
        row = db.execute(
            "SELECT pcm,rate,end,cursor FROM audio_windows WHERE session=? AND touched>=?",
            (session, time.time() - 60),
        ).fetchone()
        if row:
            _, prev_rate, prev_end, cursor = row
            overlap = prev_end - start
            if overlap > _CONT_TOLERANCE_SEC or end <= prev_end + 0.05:
                return None  # replay/overlap must not count speech twice
            if overlap > 0 and prev_rate == rate:
                trim_samples = min(len(pcm) // 2, int(round(overlap * rate)))
                pcm = pcm[trim_samples * 2:]
                start = prev_end
                end = start + len(pcm) / (rate * 2)
        continuous = row is not None and prev_rate == rate and abs(start - prev_end) <= _CONT_TOLERANCE_SEC
        previous = row[0] if continuous else b""
        limit = rate * 2 * 10
        if len(previous) == limit and len(pcm) <= limit:
            # The oldest sample is at cursor. Once full, update only the new
            # bytes. The cursor and PCM commit together and survive a restart.
            with db.blobopen("audio_windows", "pcm", session) as blob:
                blob.seek(cursor)
                first = min(limit - cursor, len(pcm))
                blob.write(pcm[:first])
                if first < len(pcm):
                    blob.seek(0)
                    blob.write(pcm[first:])
            db.execute("UPDATE audio_windows SET cursor=?,end=?,touched=? WHERE session=?",
                       ((cursor + len(pcm)) % limit, end, time.time(), session))
            previous = previous[cursor:] + previous[:cursor]
            window = previous[len(pcm):] + pcm
        else:
            window = (previous + pcm)[-limit:]
            db.execute("INSERT OR REPLACE INTO audio_windows(session,pcm,rate,end,touched,cursor) "
                       "VALUES (?,?,?,?,?,0)", (session, window, rate, end, time.time()))
        return window, end-len(window)/(rate*2), end, continuous
    return write(persist)
