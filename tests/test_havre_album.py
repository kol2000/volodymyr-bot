import copy,json,unittest
from pathlib import Path
from datetime import datetime,timezone
from attach_match_album import album,candidates,confirm_caption
from attach_goal_video import AttachError

class HavreHistoryTests(unittest.TestCase):
 def test_retry_only_transient_download_errors(self):
  from unittest.mock import patch
  from attach_match_album import download_album_clip
  from goal_videos import VideoError
  with patch('attach_match_album.fetch_public',side_effect=[VideoError('network_error'),b'mp4']) as fetch:
   self.assertEqual(download_album_clip('url','idmanvideo/7464'),b'mp4')
   self.assertEqual(fetch.call_count,2)
  for reason in ('not_mp4','video_too_large','http_404','network_error'):
   with patch('attach_match_album.fetch_public',side_effect=VideoError(reason)) as fetch:
    with self.assertRaises(AttachError):download_album_clip('url','idmanvideo/7464')
    self.assertEqual(fetch.call_count,2 if reason=='network_error' else 1)

 def test_six_goal_album_targets_only_final_post(self):
  f=json.loads((Path(__file__).parent/'fixtures/havre_album_20261030.json').read_text())
  html='<div class="tgme_widget_message" data-post="'+f['source']+'"><div class="tgme_widget_message_text">'+f['caption']+'</div>'
  for i in f['children']:html+=f'<a class="grouped_media_wrap" href="https://t.me/idmanvideo/{i}?single"><video src="https://cdn1.telesco.pe/file/{i}.mp4"></video></a>'
  html+='<time datetime="'+datetime.fromtimestamp(f['stamp'],timezone.utc).isoformat()+'"></time></div>'
  text,stamp,items=album(html,f['source'])
  self.assertEqual([i[0] for i in items],f['children'])
  entry=dict(source=f['source'],text=text,stamp=stamp,children=f['children'])
  now=f['posts'][0][1]+60
  options=candidates(f['selected'],f['posts'],[entry],now)
  self.assertEqual(options,[dict(date='2026-10-30',message_id=1200602,source='idmanvideo/7463',apply=True)])
  for caption in ['"Havr" 1:5 Lyon','"Havr" 1:4 PSJ','PSJ 1:5 Havr','Havreville 1:5 PSJ','архив Havr 1:5 PSJ']:
   with self.subTest(caption=caption),self.assertRaises(AttachError):confirm_caption(caption,'Гавр','ПСЖ',(1,5))
  self.assertEqual(candidates(f['selected'],f['posts'],[{**entry,'stamp':f['selected'][0]['kickoff']-1}],now),[])
  self.assertEqual(candidates(f['selected'],f['posts'],[entry,{**entry,'source':'idmanvideo/9999'}],now),[])
