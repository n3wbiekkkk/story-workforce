"""Exercise CLI state transitions in a disposable studio. Never uses real stories."""
from pathlib import Path
import csv,json,subprocess,sys,tempfile,unittest
from studio import makeplan
from flow import graph,GOALS,TEAM

HERE=Path(__file__).resolve().parent
class Workflow(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d=Path(tmp.name).resolve()
        self.run_cli('init')
    def run_cli(self,*args,bad=False):
        v=subprocess.run([sys.executable,str(HERE/'flow.py'),'--root',str(self.d),*map(str,args)],encoding="utf-8",capture_output=True)
        if bad:
            self.assertNotEqual(v.returncode,0)
            self.assertIn('STOP',v.stderr)
            return
        self.assertEqual(v.returncode,0,v.stderr)
        return json.loads(v.stdout)
    def test_all_goals(self):
        for g in GOALS:
            for mode in ('existing','choose','silent','preset'):
                if g=='auditions'and mode!='choose' or (mode=='silent' and g in ('voices','audio')):continue
                seen=set()
                for k,deps in graph(g,mode,False).items():
                    self.assertTrue(set(deps)<=seen)
                    self.assertIn(k,TEAM)
                    seen.add(k)
                self.assertIn('close',seen)
                if mode!='choose':self.assertNotIn('audition',seen)
                if g=='audio':self.assertNotIn('picture',seen)
                if mode=='silent':self.assertNotIn('voice',seen)
    def test_project(self):
        self.run_cli('new','film','--goal','youtube','--idea','ละครทดสอบ')
        self.run_cli('new','film','--goal','script','--idea','test',bad=True)
        self.run_cli('new','../x','--goal','script','--idea','test',bad=True)
        p=self.d/'stories'/'film'
        self.run_cli('done','film','script','--rev',0,'--files','brief.md','--note','x',bad=True)
        self.run_cli('done','film','brief','--rev',0,'--files','brief.md','../film/brief.md','--note','x',bad=True)
        for rev,step in enumerate(('brief','concept','script','edit','plan')):
            f='brief.md' if rev==0 else 'work/'+step+'/v1.txt'
            if rev:(p/f).write_text('test '+step)
            s=self.run_cli('done','film',step,'--rev',rev,'--note','test','--files',f)
        self.assertEqual([x['step'] for x in s['ready']],['audition','boards'])
        self.run_cli('hold','film','audition','--rev',4,'--note','stale',bad=True)
        self.run_cli('done','film','audition','--rev',5,'--note','missing','--files','brief.md',bad=True)
        s=self.run_cli('hold','film','audition','--rev',5,'--note','wait')
        self.assertEqual(s['waiting'],{'audition':'wait'})
        self.assertEqual([x['step'] for x in s['ready']],['boards'])
        (p/'work/script/v1.txt').write_text('new version')
        s=self.run_cli('status','film','--deep')
        self.assertEqual(s['state']['script'],'changed')
        self.assertEqual(s['state']['boards'],'dependency')
        s=self.run_cli('reopen','film','concept','--rev',6,'--note','new direction')
        self.assertEqual(s['state']['concept'],'reopened')
    def test_series(self):
        a=self.d/'series'/'test'
        a.mkdir()
        (a/'canon.md').write_text('first')
        s=self.run_cli('new','ep-a','--series','test','--goal','script','--idea','episode','--supplied')
        (a/'canon.md').write_text('second')
        t=self.run_cli('new','ep-b','--series','test','--goal','audio','--voice','existing','--idea','another episode')
        self.assertNotEqual(s['project']['uid'],t['project']['uid'])
        self.assertEqual((Path(s['path'])/'canon.md').read_text(),'first')
        self.assertEqual((Path(t['path'])/'canon.md').read_text(),'second')
        self.assertEqual(len(self.run_cli('list')),2)
        self.assertNotIn('concept',s['state'])
        self.assertNotIn('cast',t['state'])
        s=self.run_cli('extend','ep-a','--goal','video','--rev',0)
        self.assertEqual(s['revision'],1)
        self.assertIn('master',s['state'])
        self.run_cli('extend','ep-a','--goal','ideas','--rev',1,bad=True)
    def test_cues(self):
        out=self.run_cli('new','plan','--goal','plan','--idea','test')
        p=Path(out['path'])
        with (p/'cast.csv').open('a',encoding='utf-8',newline='')as f:csv.writer(f).writerow(['A','ตัวอย่าง','ทดสอบ',1,''])
        with (p/'cues.csv').open('a',encoding='utf-8',newline='')as f:
            csv.writer(f).writerows([['01001',1,'one','A','s1',0.2,'ไปไหน','01001','ask','a','stand',''],['01002',1,'one','-','s2',1,'เงียบ','','','','pause',''],['02001',2,'two','a','s3',0.5,'ไปไหน','01001','','b','look','']])
        cast,plan,jobs,shots=makeplan(p)
        self.assertEqual((len(cast),len(plan),len(jobs),len(shots)),(1,3,1,3))
        self.assertEqual(shots[-1]['visible'],'b')
        with (p/'cues.csv').open('a',encoding='utf-8',newline='')as f:csv.writer(f).writerow(['02002',2,'two','A','s4',0.2,'คำใหม่','01001','','b','x',''])
        with self.assertRaises(ValueError):makeplan(p)

if __name__=='__main__':unittest.main()
