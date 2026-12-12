import unittest
from elite_access.current_menu_provider import _speech_chunks

class Boundaries(unittest.TestCase):
 def check_lossless(self,text):
  parts=_speech_chunks(text);self.assertEqual(''.join(parts),text);self.assertTrue(all(p.strip() and 0<len(p)<=4096 for p in parts));return parts
 def test_prefer_last_space_without_cutting_word(self):
  text='a'*153+' handheld device works '+ 'z'*180
  parts=self.check_lossless(text);self.assertTrue(parts[0].endswith(' '));self.assertTrue(parts[1].startswith('handheld device'))
 def test_punctuation_without_space(self):
  text='a'*143+'.'+'nextword'*30
  parts=self.check_lossless(text);self.assertTrue(parts[0].endswith('.'));self.assertTrue(parts[1].startswith('nextword'))
 def test_no_boundary_uses_existing_hard_cut(self):
  parts=self.check_lossless('x'*400);self.assertEqual([len(x) for x in parts],[160,160,80])
 def test_unicode_clusters_and_trailing_spaces(self):
  for text in ('A'+'\u0301'*200+' '*200,'x'*150+' e\u0301 '+ 'z'*300,'x'*150+' 👩\u200d💻 '+ 'z'*300,'x'*150+' 🇰🇷 '+ 'z'*300,'a'+' '*2048+'b'+'z'*4096):
   with self.subTest(length=len(text)):
    parts=self.check_lossless(text)
    self.assertTrue(all(not p.startswith(('\u0301','\u200d','🇷')) and not p.endswith(('\u200d','🇰')) for p in parts))
 def test_exact_transport_bound(self):
  self.check_lossless('x'*4096);self.check_lossless('x'*4097);self.check_lossless('a'+'\u0301'*200+' '*200)
 def test_whitespace_delimiters_preserved(self):
  self.check_lossless('a'*130+'\n\t  '+'word '*100)
 def test_filename_stays_whole_when_prior_whitespace_is_available(self):
  text='x'*140+' VisitedStarsCache.dat next '+'z'*200
  parts=self.check_lossless(text)
  self.assertEqual(parts[0],'x'*140+' ')
  self.assertTrue(parts[1].startswith('VisitedStarsCache.dat '))
 def test_observed_help_word_is_not_cut(self):
  text=('Report Issue, 현재 표시 4개 중 1, 설명: Report any problems on the Issue Tracker, '
        'or contribute to issues reported by other users.\n\nThis QR code will direct your handheld device to the Issue Tracker.')
  parts=self.check_lossless(text)
  self.assertTrue(parts[0].endswith('your '));self.assertTrue(parts[1].startswith('handheld '))

if __name__=='__main__':unittest.main(verbosity=2)

