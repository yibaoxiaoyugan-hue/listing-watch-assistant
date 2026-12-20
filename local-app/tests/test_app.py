import os, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import app

class MonitorTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();app.DB=Path(self.tmp.name)/'db.sqlite'
  with app.db() as c:c.executescript('CREATE TABLE settings(key TEXT PRIMARY KEY,value TEXT);CREATE TABLE watches(uuid TEXT PRIMARY KEY,asin TEXT,market TEXT,seen INTEGER DEFAULT 0,initialized INTEGER DEFAULT 0,last_error TEXT DEFAULT "",last_notice TEXT DEFAULT "");')
  app.save_settings('key','飞书','https://open.feishu.cn/open-apis/bot/v2/hook/example')
 def tearDown(self):self.tmp.cleanup()
 def test_webhook_validation(self):
  with self.assertRaises(ValueError):app.save_settings('key','飞书','https://evil.example/anything')
 def test_add_and_reject_invalid(self):
  with patch.object(app,'call_engine',return_value={'uuid':'w1'}) as engine:
   r=app.add_watches('JP','B0DT4RGDSJ');self.assertIn('等待',r[0]['status']);self.assertEqual(engine.call_args.args[2]['url'],'https://www.amazon.co.jp/dp/B0DT4RGDSJ')
  with self.assertRaises(ValueError):app.add_watches('JP','123')
 def test_first_is_baseline_then_change_sends_once(self):
  with app.db() as c:c.execute('INSERT INTO watches(uuid,asin,market) VALUES (?,?,?)',('w1','B0DT4RGDSJ','JP'))
  with patch.object(app,'call_engine',return_value={'w1':{'last_checked':10,'last_changed':10,'last_error':False}}),patch.object(app,'send_message') as send:
   app.poll_once();send.assert_not_called()
  with patch.object(app,'call_engine',return_value={'w1':{'last_checked':20,'last_changed':20,'last_error':False}}),patch.object(app,'send_message') as send:
   app.poll_once();app.poll_once();self.assertEqual(send.call_count,1)
 def test_failure_does_not_advance_or_alert(self):
  with app.db() as c:c.execute('INSERT INTO watches(uuid,asin,market,initialized,seen) VALUES (?,?,?,?,?)',('w1','B0DT4RGDSJ','JP',1,10))
  with patch.object(app,'call_engine',return_value={'w1':{'last_checked':20,'last_changed':20,'last_error':'blocked'}}),patch.object(app,'send_message') as send:
   app.poll_once();send.assert_not_called()
  with app.db() as c:r=c.execute('SELECT seen,last_error FROM watches').fetchone();self.assertEqual(r['seen'],10);self.assertTrue(r['last_error'])
if __name__=='__main__':unittest.main()
