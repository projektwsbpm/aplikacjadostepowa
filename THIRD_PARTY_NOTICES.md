# Third-party components

The application uses PySide6/Qt, OpenCV, NumPy, pyodbc, argon2-cffi, keyring, pygrabber, aiortc and sounddevice under their respective upstream licenses. Dependencies retain their distributed license metadata; no ownership of these components is claimed.

The intercom uses aiortc (BSD-3-Clause) and sounddevice (MIT) with PortAudio.
It negotiates Opus and uses DTLS-SRTP. Acoustic echo cancellation uses
SpeexDSP (BSD-3-Clause). See docs/SpeexDSP-LICENSE.txt in the binary distribution.

Face detection and recognition models come from the official OpenCV Zoo:
https://github.com/opencv/opencv_zoo
Pinned revision: `48b10fa505aeb51fbd127fc60a5c660040e823b7`.
The download helper retrieves each model's upstream LICENSE alongside its ONNX file. Preserve those files when redistributing the model directory. Models are not committed to this source repository.

Qt/PySide6: https://doc.qt.io/qtforpython-6/licenses.html
OpenCV: https://opencv.org/license/
NumPy: https://numpy.org/doc/stable/license.html
PyInstaller bundles the application for Windows; its bootloader exception applies to the generated executable. The application remains a source-available classroom project; this repository does not assign an additional open-source license to project-owned code.

Passive anti-spoofing uses MiniFASNetV2 and MiniFASNetV1SE from Minivision Silent-Face-Anti-Spoofing (Apache-2.0), exported to ONNX by yakhyo/face-anti-spoofing.
Model source: https://github.com/yakhyo/face-anti-spoofing/releases/tag/weights
SHA-256: b32929adc2d9c34b9486f8c4c7bc97c1b69bc0ea9befefc380e4faae4e463907
The original and export-project licenses are included in docs and copied beside the model during packaging. The app uses the export's BGR, unnormalized 80x80 input and crop scales 2.7 (V2) and 4.0 (V1SE). Its inference adapter is implemented locally.
This experimental RGB check depends on camera and lighting, is not certified PAD, and does not guarantee resistance to photographs, screens or replay attacks. A high model score is not a calibrated probability.

MiniFASNetV1SE ONNX SHA-256: ebab7f90c7833fbccd46d3a555410e78d969db5438e169b6524be444862b3676.
