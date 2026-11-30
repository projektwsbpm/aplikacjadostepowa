# Third-party components

The application uses PySide6/Qt, OpenCV, NumPy, pyodbc, argon2-cffi, keyring and pygrabber under their respective upstream licenses. Dependencies retain their distributed license metadata; no ownership of these components is claimed.

Face detection and recognition models come from the official OpenCV Zoo:
https://github.com/opencv/opencv_zoo
Pinned revision: `48b10fa505aeb51fbd127fc60a5c660040e823b7`.
The download helper retrieves each model's upstream LICENSE alongside its ONNX file. Preserve those files when redistributing the model directory. Models are not committed to this source repository.

Qt/PySide6: https://doc.qt.io/qtforpython-6/licenses.html
OpenCV: https://opencv.org/license/
NumPy: https://numpy.org/doc/stable/license.html
PyInstaller bundles the application for Windows; its bootloader exception applies to the generated executable. The application remains a source-available classroom project; this repository does not assign an additional open-source license to project-owned code.
