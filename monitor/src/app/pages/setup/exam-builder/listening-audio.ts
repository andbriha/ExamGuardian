const sampleRate = 16000;
export const examAudioLimit = 12 * 1024 * 1024;

// A common PCM format keeps browser preview and Qt playback identical.
export function pcmWave(samples: Float32Array): Uint8Array<ArrayBuffer> {
  const bytes = new Uint8Array(44 + samples.length * 2);
  const header = new DataView(bytes.buffer);
  const label = (offset: number, text: string) => bytes.set(new TextEncoder().encode(text), offset);
  label(0, 'RIFF');
  header.setUint32(4, bytes.length - 8, true);
  label(8, 'WAVEfmt ');
  header.setUint32(16, 16, true);
  header.setUint16(20, 1, true);
  header.setUint16(22, 1, true);
  header.setUint32(24, sampleRate, true);
  header.setUint32(28, sampleRate * 2, true);
  header.setUint16(32, 2, true);
  header.setUint16(34, 16, true);
  label(36, 'data');
  header.setUint32(40, samples.length * 2, true);
  samples.forEach((value, index) => {
    const sample = Math.max(-1, Math.min(1, value));
    header.setInt16(44 + index * 2, Math.round(sample * (sample < 0 ? 32768 : 32767)), true);
  });
  return bytes;
}

export async function prepareAudio(file: File, remaining: number) {
  if (!file.size || file.size > 32 * 1024 * 1024 || !/\.(mp3|wav)$/i.test(file.name))
    throw new Error('Choose a non-empty MP3 or WAV file up to 32 MiB.');
  const decoder = new OfflineAudioContext(1, 1, sampleRate);
  const decoded = await decoder.decodeAudioData(await file.arrayBuffer())
    .catch(() => { throw new Error('Could not decode this recording. Try a different MP3 or WAV file.'); });
  if (!decoded.length || decoded.duration > 180) throw new Error('Choose a recording up to three minutes long.');
  if (44 + decoded.length * 2 > remaining) throw new Error('The exam exceeds 12 MiB of converted audio.');
  const mono = new Float32Array(decoded.length);
  for (let channel = 0; channel < decoded.numberOfChannels; channel++) {
    const values = decoded.getChannelData(channel);
    for (let i = 0; i < mono.length; i++) mono[i] += values[i] / decoded.numberOfChannels;
  }
  const wav = pcmWave(mono);
  const parts: string[] = [];
  for (let i = 0; i < wav.length; i += 16384)
    parts.push(String.fromCharCode(...wav.subarray(i, i + 16384)));
  const base64 = btoa(parts.join(''));
  const url = URL.createObjectURL(new Blob([wav], {type: 'audio/wav'}));
  return {name: file.name, bytes: wav.length, url, base64};
}
