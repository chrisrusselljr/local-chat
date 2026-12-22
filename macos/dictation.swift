// Speech to text, by the recogniser built into macOS and only on this Mac. The
// sound is never saved, and nothing is sent anywhere.

import AVFoundation
import Speech

final class Dictation {
    /// Everything said so far, whether that is final, and what went wrong if anything.
    var onText: (_ session: String, _ text: String, _ done: Bool, _ problem: String?) -> Void =
        { _, _, _, _ in }

    private let audio = AVAudioEngine()
    private var session = ""  // The page's name for this dictation. Empty when there is none.
    private var request: SFSpeechAudioBufferRecognitionRequest?
    private var task: SFSpeechRecognitionTask?
    private var settled: [String] = []
    private var current = ""

    /// Replaces a dictation still in progress. `terms` are names and technical words
    /// it would otherwise mishear.
    func start(session: String, terms: [String]) {
        clear()
        self.session = session
        SFSpeechRecognizer.requestAuthorization { speech in
            AVCaptureDevice.requestAccess(for: .audio) { microphone in
                DispatchQueue.main.async {
                    guard self.session == session else { return }  // Stopped meanwhile.
                    guard speech == .authorized, microphone else {
                        return self.end(
                            "Allow Local Chat under Microphone and Speech Recognition in System "
                                + "Settings › Privacy & Security, then try again.")
                    }
                    do { try self.listen(for: terms) } catch {
                        self.end("The microphone did not start: \(error.localizedDescription)")
                    }
                }
            }
        }
    }

    /// Stop listening. The last words still arrive, then `done`.
    func stop(session: String) {
        guard session == self.session else { return }
        guard let request else { return end() }  // It was still asking for permission.
        silence()
        request.endAudio()
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) {  // Silence may never be “final”.
            if self.session == session { self.end() }
        }
    }

    private func listen(for terms: [String]) throws {
        guard let recogniser = SFSpeechRecognizer(), recogniser.supportsOnDeviceRecognition else {
            return end("macOS cannot recognise your language on this Mac without the internet.")
        }
        let input = audio.inputNode
        let format = input.outputFormat(forBus: 0)
        guard format.sampleRate > 0 else { return end("No microphone was found.") }

        let request = SFSpeechAudioBufferRecognitionRequest()
        request.requiresOnDeviceRecognition = true
        request.addsPunctuation = true
        request.contextualStrings = terms
        self.request = request
        input.installTap(onBus: 0, bufferSize: 1024, format: format) {
            buffer, _ in request.append(buffer)
        }
        audio.prepare()
        try audio.start()
        let session = self.session
        task = recogniser.recognitionTask(with: request) { result, error in
            DispatchQueue.main.async {
                if self.session == session { self.heard(result, error) }
            }
        }
    }

    private func heard(_ result: SFSpeechRecognitionResult?, _ error: Error?) {
        if let result {
            current = result.bestTranscription.formattedString
            // After a pause it starts over from nothing, so keep what it had.
            if result.speechRecognitionMetadata != nil, !current.isEmpty {
                settled.append(current)
                current = ""
            }
            onText(session, text, false, nil)
        }
        if result?.isFinal == true || error != nil { end() }
    }

    private var text: String { (settled + [current]).filter { !$0.isEmpty }.joined(separator: " ") }

    /// A tap left behind would crash the next start, so it goes even if the audio failed.
    private func silence() {
        audio.stop()
        audio.inputNode.removeTap(onBus: 0)
    }

    private func end(_ problem: String? = nil) {
        let (session, text) = (session, text)
        clear()
        onText(session, text, true, problem)
    }

    private func clear() {
        if request != nil { silence() }
        task?.cancel()
        (task, request, session, settled, current) = (nil, nil, "", [], "")
    }
}
