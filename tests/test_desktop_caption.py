import unittest
from unittest.mock import Mock

from desktop_caption import find_caption, locate_caption

CAPTION = '"Liverpul" 2 : 0 "Bornmut"   Víctor Munoz, 40' + chr(96) + ' @idmanvideo'


def line(y, *words):
    return [dict(text=w,left=300+i*90,top=y,width=60,height=14) for i,w in enumerate(words)]


class CaptionTests(unittest.TestCase):
    def setUp(self):
        self.locate=Mock(side_effect=ValueError('ui_label_missing'))

    def test_reply_preview(self):
        rows=line(120,'Liverpul','1:0','Bornmut')+line(480,'“Liverpul”','2:0','“Bornmut”')
        self.assertEqual(locate_caption(rows,CAPTION,self.locate),(330,487))

    def test_second_pass(self):
        screen=Mock(side_effect=[[],line(480,'Victor','40°')])
        self.assertEqual(find_caption(None,CAPTION,screen,self.locate,Mock()),(330,487))
        self.assertEqual(screen.call_count,2)

    def test_only_home_name_visible_in_previous_quote(self):
        rows=line(326,'"Liverpul"','"Bornmut”')+line(581,'"Bornmut"')+line(616,'Victor','Munoz,','40°')
        self.assertEqual(locate_caption(rows,CAPTION,self.locate),(420,623))
        with self.assertRaises(ValueError):
            locate_caption(rows[:3],CAPTION,self.locate)

    def test_bounded_and_ambiguous(self):
        screen=Mock(return_value=line(180,'Liverpul','Liverpul','@idmanvideo'))
        with self.assertRaisesRegex(ValueError,'caption_not_visible'):
            find_caption(None,CAPTION,screen,self.locate,Mock())
        self.assertEqual(screen.call_count,3)

    def test_previous_matching(self):
        locate=Mock(return_value=(321,321))
        self.assertEqual(locate_caption([], 'Гол с разворота',locate),(321,321))
