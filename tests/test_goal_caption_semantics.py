import unittest,json,copy
from unittest.mock import patch
from goal_caption_semantics import decision,confirms_goal,_CACHE
from broadcast_video_evidence import candidate,evidence
from goal_videos import Clip
from pathlib import Path
class SemanticTests(unittest.TestCase):
 def test_literal_quote_required(self):
  text='Мяч почти вышел. Но нет. Третий гол Рубина.'
  self.assertTrue(decision(json.dumps(dict(confirmed_goal=True,quote='Третий гол Рубина.')),text))
  for q in ('Рубин забил','почти гол',''):
   self.assertFalse(decision(json.dumps(dict(confirmed_goal=True,quote=q)),text))
  self.assertFalse(decision('no json',text))
 def test_cancelled_never_calls_model(self):
  with patch('goal_caption_semantics.http_json') as model:
   self.assertFalse(confirms_goal('Третий гол Рубина отменён.'));model.assert_not_called()
 def test_error_fails_closed(self):
  _CACHE.clear()
  with patch('goal_caption_semantics.load_config',side_effect=OSError):self.assertFalse(confirms_goal('Мяч почти вышел. Гол Рубина.'))
 def test_model_only_opens_visual_check(self):
  j=json.loads((Path(__file__).parent/'fixtures/hodza_20261121.json').read_text())
  c=Clip('matchpremier',30521,j['created']+117,'Мяч почти вышел за пределы поля. Но нет. Третий гол «Рубина».','https://t.me/matchpremier/30521')
  with patch('goal_caption_semantics.confirms_goal',return_value=True):self.assertTrue(candidate(c,j,c.timestamp+100))
  with patch('goal_caption_semantics.confirms_goal',return_value=False):self.assertFalse(candidate(c,j,c.timestamp+100))
  self.assertFalse(evidence(['РУБ 2 55:01 ЗЕН 1','РУБ 2 55:03 ЗЕН 1'],j))
  self.assertTrue(evidence(['РУБ 2 66:02 SEH 1','РУБ 2 66:04 ЗЕН 1'],j))
if __name__=='__main__':unittest.main()
