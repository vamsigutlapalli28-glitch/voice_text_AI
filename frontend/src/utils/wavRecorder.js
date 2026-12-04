/**
 * Encode Float32 PCM audio samples into a 16kHz mono 16-bit PCM WAV Blob
 * and optionally tap an active MediaStream into periodic 16kHz PCM WAV slices
 * using modern AudioWorkletNode (with ScriptProcessorNode fallback only if AudioWorklet is unsupported).
 */

const TARGET_RATE = 16000;

const PCM_CAPTURE_WORKLET_SOURCE = `
class VoiceTextPcmCaptureProcessor extends AudioWorkletProcessor {
  process(inputs) {
    const input = inputs[0];
    if (input && input[0] && input[0].length > 0) {
      const channel = input[0];
      const copy = new Float32Array(channel.length);
      copy.set(channel);
      this.port.postMessage(copy, [copy.buffer]);
    }
    return true;
  }
}
registerProcessor('voicetext-pcm-capture', VoiceTextPcmCaptureProcessor);
`;

export function downsampleFloat32(samples, inputRate, outputRate = TARGET_RATE) {
  if (!samples || !samples.length) return new Float32Array(0);
  if (inputRate === outputRate || inputRate <= 0) return samples;
  const ratio = inputRate / outputRate;
  const outLength = Math.max(1, Math.round(samples.length / ratio));
  const out = new Float32Array(outLength);
  for (let i = 0; i < outLength; i += 1) {
    const pos = i * ratio;
    const idx = Math.floor(pos);
    const frac = pos - idx;
    const next = idx + 1 < samples.length ? samples[idx + 1] : samples[idx];
    out[i] = samples[idx] * (1 - frac) + next * frac;
  }
  return out;
}

export function encodePcmToWavBlob(floatSamples, sampleRate = TARGET_RATE) {
  const numSamples = floatSamples.length;
  const buffer = new ArrayBuffer(44 + numSamples * 2);
  const view = new DataView(buffer);

  const writeString = (offset, str) => {
    for (let i = 0; i < str.length; i += 1) {
      view.setUint8(offset + i, str.charCodeAt(i));
    }
  };

  writeString(0, 'RIFF');
  view.setUint32(4, 36 + numSamples * 2, true);
  writeString(8, 'WAVE');
  writeString(12, 'fmt ');
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true); // PCM
  view.setUint16(22, 1, true); // mono
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeString(36, 'data');
  view.setUint32(40, numSamples * 2, true);

  let offset = 44;
  for (let i = 0; i < numSamples; i += 1) {
    const clamped = Math.max(-1, Math.min(1, floatSamples[i]));
    view.setInt16(offset, clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff, true);
    offset += 2;
  }

  return new Blob([buffer], { type: 'audio/wav' });
}

/**
 * Capture raw PCM from a user microphone stream either as one complete 16kHz WAV recording
 * or emitting periodic slice Blobs every `chunkSeconds` while recording runs seamlessly.
 */
export async function startPcmStreamCapture(stream, { chunkSeconds = 3.5, onChunk = null } = {}) {
  const AudioCtx = window.AudioContext || window.webkitAudioContext;
  if (!AudioCtx) {
    throw new Error('Web Audio API is not supported in this browser.');
  }

  const audioCtx = new AudioCtx();
  if (audioCtx.state === 'suspended') {
    await audioCtx.resume().catch(() => {});
  }

  const source = audioCtx.createMediaStreamSource(stream);
  const silentSink = audioCtx.createGain();
  silentSink.gain.value = 0;

  const allFrames = [];
  let sliceFrames = [];
  let sliceSamplesCount = 0;
  let chunkIndex = 0;
  let elapsedCursor = 0;
  const sliceThreshold = Math.round(audioCtx.sampleRate * chunkSeconds);

  const handlePcmBlock = (copy) => {
    allFrames.push(copy);

    if (onChunk) {
      sliceFrames.push(copy);
      sliceSamplesCount += copy.length;
      if (sliceSamplesCount >= sliceThreshold) {
        const merged = mergeFloatChunks(sliceFrames, sliceSamplesCount);
        const startSec = elapsedCursor;
        const durationSec = sliceSamplesCount / audioCtx.sampleRate;
        const endSec = startSec + durationSec;
        elapsedCursor = endSec;
        sliceFrames = [];
        sliceSamplesCount = 0;

        const downsampled = downsampleFloat32(merged, audioCtx.sampleRate, TARGET_RATE);
        const wavBlob = encodePcmToWavBlob(downsampled, TARGET_RATE);
        const currentIdx = chunkIndex;
        chunkIndex += 1;
        onChunk({
          blob: wavBlob,
          chunkIndex: currentIdx,
          startSeconds: Number(startSec.toFixed(2)),
          endSeconds: Number(endSec.toFixed(2)),
        });
      }
    }
  };

  let captureNode = null;
  let workletUrl = null;

  if (audioCtx.audioWorklet && typeof AudioWorkletNode !== 'undefined') {
    const workletBlob = new Blob([PCM_CAPTURE_WORKLET_SOURCE], { type: 'application/javascript' });
    workletUrl = URL.createObjectURL(workletBlob);
    await audioCtx.audioWorklet.addModule(workletUrl);
    captureNode = new AudioWorkletNode(audioCtx, 'voicetext-pcm-capture', {
      numberOfInputs: 1,
      numberOfOutputs: 1,
      channelCount: 1,
    });
    captureNode.port.onmessage = (event) => {
      if (event.data instanceof Float32Array && event.data.length > 0) {
        handlePcmBlock(event.data);
      }
    };
  } else if (typeof audioCtx.createScriptProcessor === 'function') {
    captureNode = audioCtx.createScriptProcessor(4096, 1, 1);
    captureNode.onaudioprocess = (event) => {
      const channelData = event.inputBuffer.getChannelData(0);
      const copy = new Float32Array(channelData.length);
      copy.set(channelData);
      handlePcmBlock(copy);
    };
  } else {
    audioCtx.close().catch(() => {});
    throw new Error('Browser audio capture worklet is unavailable.');
  }

  source.connect(captureNode);
  captureNode.connect(silentSink);
  silentSink.connect(audioCtx.destination);

  return {
    stopAndGetFullWav() {
      try {
        if (captureNode?.port) {
          captureNode.port.onmessage = null;
        }
        captureNode?.disconnect();
        silentSink.disconnect();
        source.disconnect();
      } catch {
        // Ignore teardown race errors
      }
      if (workletUrl) {
        URL.revokeObjectURL(workletUrl);
        workletUrl = null;
      }
      const inputRate = audioCtx.sampleRate;
      audioCtx.close().catch(() => {});

      const totalCount = allFrames.reduce((acc, chunk) => acc + chunk.length, 0);
      const merged = mergeFloatChunks(allFrames, totalCount);
      const downsampled = downsampleFloat32(merged, inputRate, TARGET_RATE);
      return {
        wavBlob: encodePcmToWavBlob(downsampled, TARGET_RATE),
        durationSeconds: Number((downsampled.length / TARGET_RATE).toFixed(2)),
      };
    },
  };
}

function mergeFloatChunks(chunks, totalLength) {
  const result = new Float32Array(totalLength);
  let offset = 0;
  for (const chunk of chunks) {
    result.set(chunk, offset);
    offset += chunk.length;
  }
  return result;
}
