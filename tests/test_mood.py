import sqlite3
import unittest
import mood
import persona
import panel_settings


class MoodTests(unittest.TestCase):
    now=12*3600

    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.executescript('''CREATE TABLE messages(chat_id,message_id,human,timestamp,rateable,answer_mode,text);
            CREATE TABLE salary_votes(chat_id,message_id,user_id,direction,timestamp);''')

    def state(self,dt=0,chat=1):
        return mood.resolve(self.db,chat,'auto',self.now+dt)

    def vote(self,i,sign):
        self.db.execute("INSERT INTO messages VALUES(1,?,0,?,1,'dialog','')",(i,self.now))
        self.db.execute('INSERT INTO salary_votes VALUES(1,?,1,?,?)',(i,sign,self.now))

    def test_default_and_manual(self):
        self.assertEqual(panel_settings.DEFAULTS['virtual_mood'],'off')
        for mode in mood.MODES:
            panel_settings.validate(dict(virtual_mood=mode))
            if mode!='auto':
                self.assertEqual(mood.resolve(None,None,mode),mode)
        for bad in (True,[],None,'secret'):
            with self.assertRaises(ValueError):
                panel_settings.validate(dict(virtual_mood=bad))

    def test_vote_decay_and_scope(self):
        self.vote(1,1)
        self.vote(2,1)
        self.assertEqual(self.state(),'playful')
        self.assertEqual(self.state(chat=2),'neutral')
        self.assertEqual(self.state(1800),'good')
        self.assertEqual(self.state(3601),'neutral')
        self.assertEqual(self.state(-1),'neutral')

    def test_grumbling_is_bounded(self):
        self.vote(1,-1)
        for i in range(2,40):
            self.db.execute('INSERT INTO salary_votes VALUES(1,1,?,-1,?)',(i,self.now))
        self.assertEqual(self.state(),'neutral')
        for i in range(2,30):
            self.vote(i,-1)
        self.assertEqual(self.state(),'grumpy')
        self.assertEqual(self.state(2200),'neutral')

    def test_activity_eases_back_to_neutral(self):
        self.db.executemany("INSERT INTO messages VALUES(1,?,1,?,0,NULL,'')",[(i,self.now) for i in range(6)])
        self.assertEqual(self.state(),'playful')
        self.assertEqual(self.state(360),'good')
        self.assertEqual(self.state(540),'neutral')
        self.vote(20,-1)
        self.assertEqual(self.state(),'neutral')

    def test_activity_day_and_night(self):
        for stamp,want in [(self.now,'playful'),(23*3600,'serious')]:
            self.db.executemany("INSERT INTO messages VALUES(1,?,1,?,0,NULL,'')",[(i,stamp) for i in range(15)])
            self.assertEqual(mood.resolve(self.db,1,'auto',stamp),want)
            self.assertEqual(mood.resolve(self.db,1,'auto',stamp+901),'neutral')

    def test_score_only(self):
        self.db.execute("INSERT INTO messages VALUES(1,3,0,?,0,'football','⚽ Матчи дня')",(self.now,))
        self.assertEqual(self.state(),'neutral')
        self.db.execute("INSERT INTO messages VALUES(1,4,0,?,0,'football','⚽ Счет изменился 1:0')",(self.now,))
        self.assertEqual(self.state(),'football')
        self.assertEqual(self.state(600),'neutral')

    def test_present_activity_is_grounded(self):
        job=dict(text='Бубус, что делаешь?',_persona='ironic',_sarcasm='normal')
        mood.apply(job,'serious')
        self.assertIn('читаешь вопрос',persona.instruction(job))
        job['text']='Бубус, как дела?'
        mood.apply(job,'playful')
        self.assertNotIn('читаешь вопрос',persona.instruction(job))

    def test_style_boundaries(self):
        for flags in ({'_serious':True},{'response_control':'serious'},{'_persona':'analyst'},
                      {'_persona':'calm'},{'detailed':True},{'automatic':True},{'_sarcasm':'off'}):
            job={'text':'Привет','_persona':'ironic','_sarcasm':'normal',**flags}
            mood.apply(job,'grumpy')
            self.assertNotIn('_mood',job)
        job=dict(text='Ну и день',_persona='ironic',_sarcasm='normal')
        mood.apply(job,'football')
        self.assertNotIn('_mood',job)
        job['text']='Какой гол!'
        mood.apply(job,'football')
        self.assertIn('трибуны',persona.instruction(job))
        mood.apply(job,'grumpy')
        self.assertEqual(job['_sarcasm'],'off')
        self.assertIn('Без вымышленных историй',persona.instruction(job))
