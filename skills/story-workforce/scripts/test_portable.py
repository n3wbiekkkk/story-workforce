"""Offline smoke tests. All writes are inside a new temporary workspace."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from portable import restore_missing
from studio import makeplan
from verify import timeline

HERE = Path(__file__).resolve().parent


class PortableTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.root = self.home / 'My Studio ทดสอบ'
        self.env = dict(os.environ, STORY_WORKFORCE_ROOT=str(self.root),
                        PYTHONUTF8='0', PYTHONIOENCODING='ascii')

    def cmd(self, *args, cwd=None, fail=False):
        result = subprocess.run([sys.executable, str(HERE / 'flow.py'), *args],
                                cwd=cwd or self.home, env=self.env,
                                encoding='utf-8', capture_output=True, timeout=20)
        if fail:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('STOP', result.stderr)
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_demo_and_discovery(self):
        self.assertEqual(self.cmd('doctor')['studio'], str(self.root))
        self.assertFalse(self.root.exists())
        self.assertEqual(self.cmd('--root', 'test', 'doctor')['studio'], str(self.home/'test'))
        info = self.cmd('demo')
        self.assertEqual((info['events'],info['actors'],info['distinct'],info['replays']), (6,2,3,1))
        p = Path(info['path'])
        cast,plan,jobs,shots = makeplan(p)
        self.assertEqual(plan[-1]['src'],'01003')
        self.assertEqual(jobs['01003']['voice'],'D')
        self.assertIn('เบาะหลัง',shots[-1]['sound'])
        self.assertEqual(list((p/'release').iterdir()), [])
        self.assertEqual(self.cmd('status','last-stop','--deep')['revision'],0)
        self.cmd('demo',fail=True)
        self.env.pop('STORY_WORKFORCE_ROOT')
        self.assertEqual(self.cmd('list',cwd=p/'work'/'script')[0]['id'],'last-stop')

    def test_copy_across_filesystems(self):
        p = Path(self.cmd('new','ep','--goal','script','--idea','ห้องว่าง')['path'])
        self.cmd('done','ep','brief','--note','บรีฟ','--rev','0','--files','brief.md')
        path = p/'work'/'concept'/'note.txt'
        path.write_bytes(b'hello')
        result = self.cmd('done','ep','concept','--rev','1','--note','ตรวจแล้ว',
                          '--files',r'work\concept\note.txt')
        self.assertEqual(result['latest']['concept']['files'],['work/concept/note.txt'])
        dest = self.home/'copy'
        shutil.copytree(self.root,dest)
        self.env['STORY_WORKFORCE_ROOT'] = str(dest)
        copied = dest/path.relative_to(self.root)
        os.utime(copied,(1000000000,1000000000))
        for options in [(),('--deep',)]:
            self.assertEqual(self.cmd('status','ep',*options)['state']['concept'],'recorded')
        copied.write_bytes(b'world')
        self.assertEqual(self.cmd('status','ep','--deep')['state']['concept'],'changed')

    def test_reject_device_names_and_other_drives(self):
        for name in ('con','com1','nul','lpt3'):
            self.cmd('new',name,'--goal','script','--idea','test',fail=True)
        self.assertFalse(self.root.exists())
        self.cmd('new','test','--goal','script','--idea','test')
        for name in ('C:/x','..\\folder\\y','/file','D:note'):
            self.cmd('done','test','brief','--rev','0','--note','x','--files','brief.md',name,fail=True)

    def test_no_hard_links(self):
        src,dst = self.home/'in',self.home/'out'
        src.write_bytes(b'keep')
        with patch('os.link',side_effect=OSError('no links')):
            restore_missing(src,dst)
            src.write_bytes(b'new')
            with self.assertRaises(FileExistsError):
                restore_missing(src,dst)
        self.assertEqual(dst.read_bytes(),b'keep')

    def test_timeline(self):
        q=dict(id='01001',chapter=1,title='ฉาก',r='A',src='01001',text='test')
        plan=self.home/'plan.json'
        plan.write_text(json.dumps([q]),encoding='utf-8')
        for fps in (24,25,30,48,50,60):
            cue=dict(q,frames=fps,num=1,start=0,amp=[1]*fps,wave=[1]*fps,
                     file=r'wav\01001.wav',delay=0.1,dur=0.7)
            data=dict(fps=fps,frames=fps,cues=[cue],subs=[[0.1,0.8,'test']])
            (self.home/'time01.json').write_text(json.dumps(data),encoding='utf-8')
            stats,subs,chapters,positions=timeline(plan,self.home,fps)
            self.assertEqual(stats['frames'],fps)
            self.assertAlmostEqual(positions[0][2],0.8)
            with self.assertRaises(ValueError):
                timeline(plan,self.home,23)


if __name__ == '__main__':
    unittest.main()
