# Voice-Cloning Consent Verification

Every cloned voice (instant or professional) requires a recorded consent statement. Verification runs **on the server** inside `POST /api/voices/clone` and cannot be skipped. The pre-check in the UI (`POST /api/voices/consent/check`) only previews the same analysis and never creates a voice.

## Policy

All conditions must pass. These thresholds are unchanged from the original implementation.

| Check | How | Threshold |
|---|---|---|
| A real transcript | Whisper (`whisper_default_model`, English) on the consent recording | must be non-empty; **a blank transcript can never pass** |
| Statement read | Character similarity of the normalized transcript vs. the statement | **≥ 0.55** |
| Speaker's name spoken | Every name token must be heard (fuzzy match against heard words) | **≥ 0.60** per token |
| Same person as the samples | ECAPA speaker-embedding cosine similarity between the consent speech and the samples | **≥ 0.35** |
| Recording usable | Not silent (peak ≥ −60 dBFS) and at least 3 s long | — |
| Attestation | The user confirms they have the right to clone the voice | required |

The statement is `I, <speaker name>, confirm that this is my voice and I consent to EchoMind creating a synthetic copy of it for my personal use.` The verification report (transcript, scores, similarity, audio levels) is stored with the voice and shown in the Voice Library.

## Changes made on 2026-11-06, and why

These came out of investigating a reported failure: "match 0%; heard: ''". The browser recording turned out to be 4.4 s of pure digital silence (all 70,080 samples were zero); the microphone delivered no audio.

| Change | Why | Effect on security |
|---|---|---|
| Measure the recording's level, duration and speech before transcribing; report **silent** / **too short** / **very quiet** explicitly | A silent recording was reported as "match 0%", which gave the user no hint about the microphone | None. Silent and too-short recordings still fail. |
| Normalize the gain before speech recognition (≤ +30 dB) | Quiet laptop microphones were transcribed poorly | None. The words must still be recognized and must match the statement and name. |
| If VAD-filtered transcription is empty, retry once without VAD | Silero VAD can drop very quiet speech entirely | None. A retry that also yields nothing still fails. |
| Normalize curly vs. straight apostrophes | Transcription punctuation varies | Negligible |
| Name matching also compares adjacent word pairs | A transcriber may split a name ("Mc Donald") | Tested: a recording **without** the name still fails (score 0.44 < 0.60) |
| "Very quiet" is a **warning**, not a failure | Quiet-but-intelligible consent, read by the right person, satisfies the policy | None. It still needs the statement, the name and the same speaker. |
| Word-by-word report: which statement words were heard, closest word for each name part | Lets the user see exactly what to fix | Display only |
| UI: live input-level meter, microphone selector, "no sound reaching the browser" warning, playback before submit, Record again, **Create** disabled until the check passes | Prevents wasted submissions and explains failures | The server still re-verifies independently |

## Tests

These run real inference on synthetic speech from EchoMind's Kokoro voices; no real person's voice is used.

| Test | Expectation |
|---|---|
| `test_consent_positive_wav_and_browser_webm` | The statement read by the sample speaker passes, as WAV and as browser WebM/Opus |
| `test_consent_silent_recording_is_explained` | A silent WebM recording (the reported failure) fails with a "silent … microphone" explanation; `/clone` refuses it the same way |
| `test_consent_noise_only_never_passes` | White noise never passes |
| `test_consent_too_short` | A 1.5 s clip fails as too short |
| `test_consent_missing_speaker_name` | The statement without the name fails; "Lance" and "Morgan" are reported missing |
| `test_consent_wrong_speaker_detected_in_check` | Another voice reading the statement fails on speaker similarity |
| `test_consent_quiet_but_intelligible_passes_with_warning` | −51 dBFS speech passes with a warning |
| `test_consent_check_rejects_invalid_and_empty_files`, `test_clone_rejects_invalid_consent_file` | Non-audio, empty and wrong-type files are rejected (422/415) |
| `test_clone_requires_matching_consent_speaker`, `test_consent_statement_must_match` | End-to-end cloning rejects the wrong speaker and the wrong statement |
| `frontend/e2e/consent.spec.ts` | Through a real browser microphone: a verified recording leads to a created voice; a silent microphone shows a live warning and blocks cloning; a missing name is struck through |
