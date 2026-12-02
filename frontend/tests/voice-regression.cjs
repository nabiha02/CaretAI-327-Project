// Exercise the actual voice callbacks with synthetic recognition and speech events.
// No browser session, microphone, API, or patient data is used.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const ts = require('typescript');

const source = fs.readFileSync(path.join(__dirname, '../src/patient/layout/PatientApp.tsx'), 'utf8');
function between(start, end) {
  const a = source.indexOf(start), b = source.indexOf(end, a);
  assert.ok(a >= 0 && b > a, `Missing voice callback ${start}`);
  return source.slice(a, b);
}
const input = between('  const pauseRecognition =', '  const updatePendingVoiceText =')
  + between('  const checkVoiceSafety =', '  const sendPendingVoiceText =')
  + '\nreturn { speakResponse, startSpeechRecognition, finishVoiceTurn, sendVoiceTurn, updateVoiceTranscript };';
const compiled = ts.transpileModule(input, { compilerOptions: { target: ts.ScriptTarget.ES2020, module: ts.ModuleKind.None } }).outputText;

const recognizers = [], utterances = [], sent = [], alerts = [];
class Recognition {
  constructor() { this.active = false; recognizers.push(this); }
  start() { this.active = true; }
  stop() { this.active = false; }
}
class Utterance { constructor(text) { this.text = text; } }
const windowMock = {
  webkitSpeechRecognition: Recognition,
  speechSynthesis: {
    getVoices: () => [{ lang: 'en-US' }, { lang: 'bn-BD' }],
    cancel() {},
    speak(utterance) {
      assert.equal(recognizers.some((r) => r.active), false, 'recognition must stop before playback');
      utterances.push(utterance);
    },
  },
};
const recognitionRef = { current: null }, voiceSessionRef = { current: true };
const voiceTurnEditingRef = { current: false }, voiceAwaitingResponseRef = { current: false };
const voiceTranscriptRef = { current: '' }, voiceSafetyAlertRef = { current: false }, voiceScreenEpochRef = { current: 0 }, voicePlaybackEpochRef = { current: 0 };
let isListening = false;
const factory = new Function('window', 'SpeechSynthesisUtterance', 'consultationLanguage', 'notify', 'recognitionRef', 'voiceSessionRef', 'voiceTurnEditingRef', 'voiceAwaitingResponseRef', 'voiceTranscriptRef', 'voiceSafetyAlertRef', 'voiceScreenEpochRef', 'voicePlaybackEpochRef', 'setVoiceListening', 'setVoiceTranscript', 'setVoiceSafetyAlert', 'setVoiceCallActive', 'setVoiceTurnEditing', 'screenVoiceDraft', 'conversationStarting', 'persistPatientMessage', 'stopVoiceCall', compiled);
const api = factory(windowMock, Utterance, 'English', () => {}, recognitionRef, voiceSessionRef, voiceTurnEditingRef, voiceAwaitingResponseRef, voiceTranscriptRef, voiceSafetyAlertRef, voiceScreenEpochRef, voicePlaybackEpochRef, (value) => { isListening = value; }, () => {}, (value) => alerts.push(value), () => {}, () => {}, async (text) => ({ urgent: text.includes('cannot breathe') }), { current: false }, (text) => sent.push(text), () => { voiceSessionRef.current = false; });
const result = (words, final) => ({ 0: { transcript: words }, isFinal: final });
(async () => {
  api.startSpeechRecognition('English');
  const first = recognizers.at(-1), stale = first.onresult;
  assert.equal(isListening, false, 'starting is not yet listening');
  first.onstart();
  assert.equal(isListening, true);
  api.speakResponse('When did it start?', 'English');
  assert.equal(isListening, false, 'playback must not be labelled listening');
  const oldUtterance = utterances.at(-1);
  api.speakResponse('Please describe the concern', 'English');
  oldUtterance.onend();
  assert.equal(recognitionRef.current, null, 'canceled playback must not restart listening');
  stale({ resultIndex: 0, results: [result('When did it start?', true)] });
  assert.equal(voiceTranscriptRef.current, '', 'late assistant playback must not enter patient text');
  assert.equal(sent.length, 0);
  utterances.at(-1).onend();
  let listening = recognizers.at(-1);
  listening.onstart();
  assert.equal(isListening, true);
  listening.onerror({ error: 'no-speech' });
  assert.equal(isListening, false);
  listening.active = false;
  const timedOut = listening;
  listening.onend();
  listening = recognizers.at(-1);
  assert.notEqual(listening, timedOut, 'silence should restart recognition');
  listening.onstart();
  listening.onresult({ resultIndex: 0, results: [result('I have a headache', true)] });
  listening.onresult({ resultIndex: 1, results: [result('I have a headache', true), result('three days ago', false)] });
  assert.equal(voiceTranscriptRef.current, 'I have a headache three days ago');
  assert.equal(sent.length, 0, 'a recognition final or pause must not submit a turn');
  const late = listening.onresult;
  api.finishVoiceTurn();
  late({ resultIndex: 0, results: [result('stale playback', true)] });
  assert.equal(voiceTranscriptRef.current, 'I have a headache three days ago');
  api.updateVoiceTranscript('I have a headache for three days', 'English');
  api.sendVoiceTurn();
  assert.deepEqual(sent, ['I have a headache for three days']);
  voiceAwaitingResponseRef.current = false;
  api.startSpeechRecognition('বাংলা');
  assert.equal(recognizers.at(-1).lang, 'bn-BD');
  recognizers.at(-1).onresult({ resultIndex: 0, results: [result('I cannot breathe', false)] });
  await new Promise((resolve) => setImmediate(resolve));
  assert.ok(alerts.some((x) => x.includes('emergency') || x.includes('জরুরি')), 'interim emergency warning should not wait for Done speaking');
  assert.equal(sent.length, 1, 'safety screening must not silently submit the draft');
  voiceTurnEditingRef.current = false;
  api.startSpeechRecognition('English');
  const failing = recognizers.at(-1);
  failing.onstart();
  failing.onerror({ error: 'network' });
  assert.equal(voiceSessionRef.current, false, 'fatal recognition errors must end the session');
  assert.equal(voiceTurnEditingRef.current, true, 'fatal recognition errors must leave an editable draft');
  assert.equal(isListening, false);
  const languageInput = between('  const changeConsultationLanguage =', '  const downloadPatientData =') + '\nreturn changeConsultationLanguage;';
  const languageCode = ts.transpileModule(languageInput, { compilerOptions: { target: ts.ScriptTarget.ES2020 } }).outputText;
  let question = '', spoken = '';
  const changeLanguage = new Function('consultationLanguage', 'activeVisitIdRef', 'conversationStarting', 'setConsultationLanguage', 'notify', 'followupParentId', 'location', 'setChatMessages', 'voiceCallActive', 'voiceTurnEditingRef', 'setVoiceResponse', 'speakResponse', languageCode)('বাংলা', { current: null }, { current: false }, () => {}, () => {}, null, { pathname: '/patient/visit/voice' }, () => {}, false, { current: false }, (value) => { question = value; }, (value) => { spoken = value; });
  changeLanguage('English');
  assert.equal(question, 'What problem are you experiencing?', 'switching before starting must update the displayed prompt');
  assert.equal(spoken, '', 'switching language before starting must not start playback');
  const startupInput = between('  const requestMicrophone =', '  function transitionToPatientReview') + '\nreturn { requestMicrophone, stopVoiceCall };';
  const startupCode = ts.transpileModule(startupInput, { compilerOptions: { target: ts.ScriptTarget.ES2020 } }).outputText;
  let stopped = false, greeting = '', active = false;
  const stream = { getTracks: () => [{ stop: () => { stopped = true; } }] };
  const session = { current: false }, streamRef = { current: null };
  const startup = new Function('window', 'navigator', 'setVoicePermission', 'voiceStream', 'voiceSessionRef', 'voiceTurnEditingRef', 'setVoiceTurnEditing', 'setVoiceCallActive', 'consultationLanguage', 'voiceResponse', 'setVoiceResponse', 'speakResponse', 'notify', 'voiceScreenEpochRef', 'voicePlaybackEpochRef', 'pauseRecognition', startupCode)(windowMock, { mediaDevices: { getUserMedia: async () => stream } }, () => {}, streamRef, session, { current: false }, () => {}, (value) => { active = value; }, 'English', '', () => {}, (value) => { greeting = value; }, () => {}, { current: 0 }, { current: 0 }, () => {});
  const countBeforeStartup = recognizers.length;
  await startup.requestMicrophone();
  assert.equal(recognizers.length, countBeforeStartup, 'startup must not start and immediately stop recognition');
  assert.equal(greeting, 'What problem are you experiencing?');
  assert.equal(active, true);
  startup.stopVoiceCall();
  assert.equal(stopped, true, 'ending the call must release the microphone');
  assert.equal(active, false);
  console.log('Voice callbacks: language switching, startup, listening status, silence restart, playback isolation, correction, explicit send, Bangla locale, and interim safety passed.');
})().catch((error) => { console.error(error); process.exitCode = 1; });
