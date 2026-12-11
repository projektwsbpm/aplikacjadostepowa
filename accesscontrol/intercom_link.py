"""Paired LAN transport for the two Windows demonstration stations."""
import hmac
import json
import queue
import socket
import struct
import threading
import time

HEADER=struct.Struct('!BI')
MAX_PAYLOAD=16_004_096
CONTROL,VIDEO,AUDIO,BELL=1,2,3,4


def encode(kind,payload):
    if kind not in (CONTROL,VIDEO,AUDIO,BELL) or len(payload)>MAX_PAYLOAD:
        raise ValueError('Nieprawidłowy pakiet interkomu.')
    return HEADER.pack(kind,len(payload))+payload


def extract(buffer):
    packets=[]
    while len(buffer)>=HEADER.size:
        kind,size=HEADER.unpack_from(buffer)
        if kind not in (CONTROL,VIDEO,AUDIO,BELL) or size>MAX_PAYLOAD:
            raise ValueError('Nieprawidłowy pakiet interkomu.')
        if len(buffer)<HEADER.size+size:
            break
        packets.append((kind,bytes(buffer[HEADER.size:HEADER.size+size])))
        del buffer[:HEADER.size+size]
    return packets


class IntercomLink:
    def __init__(self,mode,host,port,token,notify):
        self.mode,self.host,self.port,self.token=mode,host,port,token
        self.notify=notify
        self.stop_event=threading.Event()
        self.outgoing=queue.Queue(64)
        self.connected=False
        self.listener=None
        self.socket=None
        self.thread=threading.Thread(target=self.run,daemon=True)

    def start(self):
        self.thread.start()

    def close(self):
        self.stop_event.set()
        self.connected=False
        for sock in (self.socket,self.listener):
            if sock:
                try:sock.shutdown(socket.SHUT_RDWR)
                except OSError:pass
                try:sock.close()
                except OSError:pass

        discovery=getattr(self,'discovery_thread',None)
        if discovery and discovery is not threading.current_thread():discovery.join(.6)

    def send(self,kind,payload):
        if not self.connected:
            return False
        try:
            self.outgoing.put_nowait(encode(kind,payload))
            return True
        except queue.Full:
            return False

    def command(self,data):
        return self.send(CONTROL,json.dumps(data).encode('utf-8'))

    def run(self):
        listener=None
        try:
            if self.mode=='controller':
                listener=socket.socket()
                self.listener=listener
                listener.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
                listener.bind(('0.0.0.0',self.port))
                listener.listen(1)
                listener.settimeout(.5)
                from .intercom_discovery import serve_discovery
                self.discovery_thread=threading.Thread(target=serve_discovery,args=(self.port,self.token,self.stop_event,self.notify),daemon=True)
                self.discovery_thread.start()
                self.notify('status','Oczekiwanie na recepcję — automatyczne wykrywanie LAN')
            while not self.stop_event.is_set():
                sock=None
                try:
                    if listener:
                        try: sock,_=listener.accept()
                        except socket.timeout: continue
                    else:
                        host=self.host
                        # Empty host is retained for direct/local pairing
                        # callers. Production reception mode resolves its
                        # host from SQL before constructing the link.
                        if host is None or str(host).lower()=='auto':
                            raise ConnectionError('Brak adresu IP manipulatora z monitoringu SQL.')
                        if host=='':
                            host='127.0.0.1'
                        sock=socket.create_connection((host,self.port),timeout=2)
                    self.socket=sock
                    if self.stop_event.is_set():break
                    sock.settimeout(.1)
                    sock.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
                    self.session(sock)
                except (OSError,ValueError,TypeError,KeyError) as exc:
                    if not self.stop_event.is_set(): self.notify('status','Brak połączenia interkomu: '+str(exc))
                finally:
                    self.connected=False
                    if sock: sock.close()
                    self.socket=None
                    self.notify('disconnected',None)
                    while not self.outgoing.empty():
                        try: self.outgoing.get_nowait()
                        except queue.Empty: break
                self.stop_event.wait(1)
        except OSError as exc:
            self.notify('status','Nie można uruchomić interkomu: '+str(exc))
        finally:
            self.stop_event.set()
            if listener: listener.close()

    def session(self,sock):
        authenticated=False
        buffer=bytearray()
        last_receive=time.monotonic()
        last_ping=last_receive
        if self.mode=='reception':
            sock.sendall(encode(CONTROL,json.dumps({'type':'hello','token':self.token}).encode()))
        while not self.stop_event.is_set():
            now=time.monotonic()
            # Before pairing, abandon a half-open connection.  Once the
            # intercom is authenticated there is deliberately no idle-call
            # timeout: a quiet conversation must remain connected until one
            # side explicitly ends it or the socket actually disappears.
            if not authenticated and now-last_receive>4:
                raise ValueError('Przekroczony czas parowania.')
            if authenticated:
                for _ in range(8):
                    try: packet=self.outgoing.get_nowait()
                    except queue.Empty: break
                    if packet[0]==BELL:sock.settimeout(3)
                    try:sock.sendall(packet)
                    finally:sock.settimeout(.1)
                if now-last_ping>2:
                    sock.sendall(encode(CONTROL,b'{"type":"ping"}'))
                    last_ping=now
            try: data=sock.recv(65536)
            except socket.timeout: continue
            if not data: return
            last_receive=now
            buffer.extend(data)
            for kind,payload in extract(buffer):
                if not authenticated:
                    if kind!=CONTROL: raise ValueError('Brak parowania.')
                    hello=json.loads(payload)
                    if not isinstance(hello,dict):raise ValueError('Nieprawidłowe parowanie.')
                    if self.mode=='controller':
                        if hello.get('type')!='hello' or not hmac.compare_digest(str(hello.get('token','')),self.token):
                            raise ValueError('Nieprawidłowy kod parowania.')
                        sock.sendall(encode(CONTROL,json.dumps({'type':'ready','token':self.token}).encode()))
                    elif hello.get('type')!='ready' or not hmac.compare_digest(str(hello.get('token','')),self.token):
                        raise ValueError('Nieprawidłowa odpowiedź interkomu.')
                    authenticated=True
                    self.connected=True
                    self.notify('connected',None)
                elif kind==CONTROL:
                    message=json.loads(payload)
                    if not isinstance(message,dict):raise ValueError('Nieprawidłowy komunikat.')
                    if message.get('type')!='ping': self.notify('command',message)
                elif kind==VIDEO:
                    self.notify('video',payload)
                elif kind==AUDIO and len(payload)<=32000:
                    self.notify('audio',payload)
                elif kind==BELL:
                    self.notify('bell',payload)
