import json,unittest
from pathlib import Path
from dataclasses import replace
from goal_videos import Clip,goal_match_reason,PublicClips,parse_channel
class SpartakHistoryTests(unittest.TestCase):
 def setUp(self):
  d=json.loads((Path(__file__).parent/'fixtures/matchpremier_spartak_20261028.json').read_text(encoding='utf-8'))
  self.job=d['jobs'][0];self.clip=Clip(**d['clips'][0])
 def test_real_caption_requires_named_shooter(self):
  self.assertEqual(goal_match_reason(self.clip,self.job,self.clip.timestamp+90),'')
  for caption in ('Этот удар Иванова будем пересматривать!','Этот удар Дмитриева мимо будем пересматривать!',
                  'Этот удар Дмитриева год назад будем пересматривать!','Этот удар будем пересматривать!'):
   self.assertTrue(goal_match_reason(replace(self.clip,text=caption),self.job,self.clip.timestamp+90))
 def test_large_media_stays_out_of_downloads_but_has_diagnostic(self):
  html='<div class="tgme_widget_message" data-post="matchpremier/30193"><div class="tgme_widget_message_text">'+self.clip.text+'</div><time datetime="2026-10-28T17:41:06+00:00"></time><div class="message_media_not_supported_label">Media is too big</div></div>'
  skipped=[]
  self.assertEqual(parse_channel(html,'matchpremier',skipped),[])
  self.assertEqual(skipped[0][1],'public_media_too_big')
  s=PublicClips(fetch=lambda url:html,clock=lambda:1)
  self.assertEqual(s.recent(),[])
  self.assertEqual(s.unavailable[0][1],'public_media_too_big')
  s.history(pages=1);s.history(pages=1)
  self.assertEqual(len(s.unavailable),1)
