// Speech to text, by the recogniser built into macOS and only on this Mac. The
// sound is never saved, and nothing is sent anywhere.

import AVFoundation
import Speech

final class Dictation {
    /// Everything said so far, whether that is final, and what went wrong if anything.
    var onText: (_ text: String, _ done: Bool, _ problem: String?) -> Void = { _, _, _ in }

    private let audio = AVAudioEngine()
    private var request: SFSpeechAudioBufferRecognitionRequest?
    private var task: SFSpeechRecognitionTask?
    private var settled: [String] = []
    private var current = ""

    /// `terms` are names and technical words it would otherwise mishear.
    func start(terms: [String]) {
        guard request == nil else { return }
        SFSpeechRecognizer.requestAuthorization { speech in
            AVCaptureDevice.requestAccess(for: .audio) { microphone in
                DispatchQueue.main.async {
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
    func stop() {
        audio.stop()
        audio.inputNode.removeTap(onBus: 0)
        request?.endAudio()
        let finishing = task
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) {  // Silence may never be “final”.
            if let finishing, finishing === self.task { self.end() }
        }
    }

    private func listen(for terms: [String]) throws {
        guard let recogniser = SFSpeechRecognizer(), recogniser.supportsOnDeviceRecognition else {
            return end("macOS cannot recognise your language on this Mac without the internet.")
        }
        (settled, current) = ([], "")
        let request = SFSpeechAudioBufferRecognitionRequest()
        request.requiresOnDeviceRecognition = true
        request.addsPunctuation = true
        request.contextualStrings = terms
        self.request = request

        let input = audio.inputNode
        input.installTap(onBus: 0, bufferSize: 1024, format: input.outputFormat(forBus: 0)) {
            buffer, _ in request.append(buffer)
        }
        audio.prepare()
        try audio.start()
        task = recogniser.recognitionTask(with: request) { result, error in
            DispatchQueue.main.async { self.heard(result, error) }
        }
    }

    private func heard(_ result: SFSpeechRecognitionResult?, _ error: Error?) {
        guard request != nil else { return }
        if let result {
            current = result.bestTranscription.formattedString
            // After a pause it starts over from nothing, so keep what it had.
            if result.speechRecognitionMetadata != nil, !current.isEmpty {
                settled.append(current)
                current = ""
            }
            onText(text, false, nil)
        }
        if result?.isFinal == true || error != nil { end() }
    }

    private var text: String { (settled + [current]).filter { !$0.isEmpty }.joined(separator: " ") }

    private func end(_ problem: String? = nil) {
        if audio.isRunning { stop() }
        task?.cancel()
        (task, request) = (nil, nil)
        onText(text, true, problem)
    }
}
