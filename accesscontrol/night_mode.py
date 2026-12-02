"""Per-entry simulation; enrollment and idle cameras never run this timer."""


class ScanImageCheck:
    def __init__(self):
        self.since={}
        self.confirmed=set()

    def update(self, snapshots, now):
        events=[]
        present=set()
        for snapshot in snapshots:
            cid=snapshot['device']['id']
            present.add(cid)
            if not snapshot.get('image_issue'):
                self.since.pop(cid,None)
                self.confirmed.discard(cid)
                continue
            if cid not in self.since:
                self.since[cid]=now
                events.append((snapshot,'camera_night_mode'))
            elif now-self.since[cid]>=5 and cid not in self.confirmed:
                self.confirmed.add(cid)
                events.append((snapshot,'camera_scan_obscured'))
        for cid in set(self.since)-present:
            self.since.pop(cid,None)
            self.confirmed.discard(cid)
        return events
