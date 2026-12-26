"""Hindi script to the Latin spellings our rules know: 'मूंगफली से एलर्जी' -> 'moongphali se allergy'.

Hindi voice typing gives Hindi script. The AI models read it well, but the safety rules are code,
so they need these words too. Words not listed here are left as they are.
"""

import re
import unicodedata

_WORDS = """
moongphali मूंगफली मुंगफली मूंगफलियां पीनट पीनट्स | kaju काजू | badam बादाम | akhrot अखरोट | pista पिस्ता
nuts नट्स नट | cashew कैश्यू | almond आलमंड | doodh दूध | milk मिल्क | dairy डेयरी डेरी | lactose लैक्टोज
paneer पनीर | dahi दही | ghee घी | butter मक्खन बटर | cheese चीज | cream क्रीम मलाई
anda अंडा अंडे अंडों अण्डा अण्डे | egg एग | gluten ग्लूटेन ग्लूटन | wheat गेहूं गेहूँ | maida मैदा | atta आटा
jhinga झींगा झींगे | prawn प्रॉन प्रॉन्स | seafood सीफूड | fish मछली फिश | soya सोया सोयाबीन | tofu टोफू
allergy एलर्जी अलर्जी एलर्जिक | intolerant इनटॉलेरेंट | problem प्रॉब्लम परेशानी समस्या | dikkat दिक्कत
free फ्री | avoid अवॉइड | bina बिना | nahi नहीं नही | mat मत | na न ना | no नो
se से | ke के | ka का | ki की | ko को | aur और | ya या | bhi भी | wala वाला | wali वाली | wale वाले | mein में
main मैं | hum हम | hoon हूं | hain हैं | hai है | sirf सिर्फ | khata खाता खाते | khati खाती
veg वेज | nonveg नॉनवेज | non नॉन | shakahari शाकाहारी | vegetarian वेजिटेरियन | vegan वीगन वेगन | jain जैन
pure प्योर शुद्ध | meat मांस मीट
haan हां | han हाँजी हांजी | ji जी | yes यस येस | ok ओके | theek ठीक | bilkul बिल्कुल बिलकुल | confirm कन्फर्म
pakka पक्का | chalega चलेगा | order ऑर्डर आर्डर | kar कर | karo करो | do दो | de दे | please प्लीज | mangwa मंगवा
kuch कुछ | khana खाना | khane खाने | accha अच्छा | chahiye चाहिए चाहिये | mujhe मुझे | bhook भूख | lagi लगी
kya क्या | aaj आज | batao बताओ | khau खाऊं खाऊ | hi हाय | hello हैलो हेलो
dosa डोसा | masala मसाला | idli इडली | biryani बिरयानी | chicken चिकन | rice राइस | dal दाल
dessert मीठा मिठाई
"""


def _plain(text: str) -> str:
    """Hindi can spell one sound in several ways. Drop the dot below, and use one nasal sign."""
    text = unicodedata.normalize("NFD", text).replace("\u093c", "").replace("\u0901", "\u0902")
    return unicodedata.normalize("NFC", text)


_LATIN = {
    _plain(word): latin
    for entry in re.split(r"[|\n]", _WORDS)
    for latin, *spellings in [entry.split() or [""]]
    for word in spellings
}


def has_hindi_script(text: str) -> bool:
    return bool(re.search(r"[\u0900-\u097f]", text))


def to_latin(text: str) -> str:
    if not has_hindi_script(text):
        return text
    text = _plain(text).replace("\u0964", ". ")  # the Hindi full stop
    return re.sub(r"[\u0900-\u097f]+", lambda m: _LATIN.get(m.group(), m.group()), text)
