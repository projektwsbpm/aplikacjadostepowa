"""Download pinned OpenCV Zoo models with SHA-256 verification. No runtime download."""
import argparse
import hashlib
from pathlib import Path
import urllib.request
import shutil

COMMIT='48b10fa505aeb51fbd127fc60a5c660040e823b7'
MODELS={
 'face_detection_yunet/face_detection_yunet_2023mar.onnx': '8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4',
 'face_recognition_sface/face_recognition_sface_2021dec.onnx': '0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79',
}


def download(destination):
    destination.mkdir(parents=True,exist_ok=True)
    for relative,expected in MODELS.items():
        target=destination/Path(relative).name
        if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest()==expected:
            print('Verified:',target.name)
            continue
        url=f'https://media.githubusercontent.com/media/opencv/opencv_zoo/{COMMIT}/models/{relative}'
        temporary=target.with_suffix('.download')
        try:
            with urllib.request.urlopen(url,timeout=60) as response,temporary.open('wb') as output:
                while block:=response.read(1024*1024):
                    output.write(block)
            if hashlib.sha256(temporary.read_bytes()).hexdigest()!=expected:
                raise RuntimeError('Model checksum mismatch: '+target.name)
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
        print('Downloaded and verified:',target.name)
    # Pinned MiniFASNet V2 ONNX export; the app runs entirely offline.
    for name,expected in [
        ('MiniFASNetV2.onnx','b32929adc2d9c34b9486f8c4c7bc97c1b69bc0ea9befefc380e4faae4e463907'),
        ('MiniFASNetV1SE.onnx','ebab7f90c7833fbccd46d3a555410e78d969db5438e169b6524be444862b3676')]:
        target=destination/name
        if not target.exists() or hashlib.sha256(target.read_bytes()).hexdigest()!=expected:
            temporary=target.with_suffix('.download')
            try:
                with urllib.request.urlopen('https://github.com/yakhyo/face-anti-spoofing/releases/download/weights/'+name,timeout=60) as response:
                    temporary.write_bytes(response.read())
                if hashlib.sha256(temporary.read_bytes()).hexdigest()!=expected:
                    raise RuntimeError('Model checksum mismatch: '+name)
                temporary.replace(target)
            finally:
                temporary.unlink(missing_ok=True)
    for notice in ('MiniFASNet_LICENSE.txt','MiniFASNet_ONNX_LICENSE.txt'):
        shutil.copyfile(Path(__file__).parent/'docs'/notice,destination/notice)
    print('Verified:',name)
    # Preserve the upstream notices beside the redistributed models.
    for folder in ('face_detection_yunet','face_recognition_sface'):
        url=f'https://raw.githubusercontent.com/opencv/opencv_zoo/{COMMIT}/models/{folder}/LICENSE'
        with urllib.request.urlopen(url,timeout=60) as response:
            (destination/(folder+'_LICENSE.txt')).write_bytes(response.read())

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=Path(__file__).resolve().parent/'models')
    download(parser.parse_args().output)
