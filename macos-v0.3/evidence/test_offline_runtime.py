import hashlib
import struct
from pathlib import Path
import tempfile
import unittest
import wave
from unittest.mock import patch

from evidence import verify_offline_runtime as probe


class RuntimeProbeTests(unittest.TestCase):
    def setUp(self):
        work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.archive = work / 'candidate.zip'
        self.archive.write_bytes(b'trusted archive fixture')
        self.digest = hashlib.sha256(self.archive.read_bytes()).hexdigest()

    def test_wrong_digest_stops_before_running_any_command(self):
        with patch.object(probe.subprocess, 'run') as run:
            with self.assertRaisesRegex(ValueError, 'ZIP SHA-256 mismatch'):
                probe.verify(self.archive, '0' * 64)
            run.assert_not_called()

    @staticmethod
    def fake_run(rate, pcm):
        def run(args, **kwargs):
            if '-c:a' in args and 'pcm_s16le' in args:
                with wave.open(str(args[-1]), 'wb') as audio:
                    audio.setparams((1, 2, rate, 0, 'NONE', 'not compressed'))
                    audio.writeframes(pcm)
            return probe.subprocess.CompletedProcess(args, 0, stdout=b'')
        return run

    def test_mismatched_decoded_pcm_fails_probe(self):
        with patch.object(probe.subprocess, 'run', side_effect=self.fake_run(48000, bytes(24000))) as run:
            with self.assertRaisesRegex(ValueError, 'decoded PCM differs'):
                probe.verify(self.archive, self.digest)
        calls = [c.args[0] for c in run.call_args_list]
        self.assertEqual(len(calls), 6)
        self.assertEqual(tuple(calls[3][2:]), probe.SYMBOLS)
        self.assertEqual(calls[-1][-1].suffix, '.wav')

    def test_invalid_decoded_wav_reports_failure_despite_zero_exit(self):
        def run(args, **kwargs):
            if '-c:a' in args and 'pcm_s16le' in args:
                args[-1].write_bytes(data)
            return probe.subprocess.CompletedProcess(args, 0, stdout=b'')

        for data in (b'', b'not a WAV header'):
            with self.subTest(data=data), patch.object(probe.subprocess, 'run', side_effect=run):
                with self.assertRaisesRegex(ValueError, 'invalid or incomplete decoded WAV'):
                    probe.verify(self.archive, self.digest)

    def test_stereo_channel_swap_fails_even_when_wav_parameters_match(self):
        source = struct.pack('<hhhh', 100, -200, 300, -400)
        swapped = struct.pack('<hhhh', -200, 100, -400, 300)

        def run(*args, **kwargs):
            if 'pcm_s16le' in args:
                with wave.open(str(args[-1]), 'wb') as audio:
                    audio.setparams((2, 2, 44100, 0, 'NONE', 'not compressed'))
                    audio.writeframes(swapped)

        with self.assertRaisesRegex(ValueError, 'decoded PCM differs'):
            probe.roundtrip(run, 'ffmpeg', self.archive.parent, {}, 'stereo', 2, 44100, source)

    def test_wrong_sample_rate_fails_even_when_pcm_matches(self):
        pcm = b''.join(struct.pack('<h', (i * 271) % 65536 - 32768) for i in range(12000))
        with patch.object(probe.subprocess, 'run', side_effect=self.fake_run(44100, pcm)):
            with self.assertRaisesRegex(ValueError, 'decoded WAV parameters differ'):
                probe.verify(self.archive, self.digest)
