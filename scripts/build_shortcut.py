"""Build an unsigned Send to Matins shortcut; `shortcuts sign` signs it after.

    python scripts/build_shortcut.py out.shortcut          # link only, any app
    python scripts/build_shortcut.py out.shortcut --page   # Safari: the page itself

The page variant reads the article the reader is looking at in Safari (signed
in, past any bot challenge) and sends it with the link, so Matins prints what
the reader saw instead of fetching a page that refuses its server.
"""
import plistlib
import sys
import uuid

OC="￼"
address_uuid=str(uuid.uuid4()).upper()
script_uuid=str(uuid.uuid4()).upper()
def token(s_before,var,after=""):
    return {"Value":{"string":s_before+OC+after,"attachmentsByRange":{f"{{{len(s_before)},1}}":var}},"WFSerializationType":"WFTextTokenString"}
def field(key,value):
    return {"WFItemType":0,"WFKey":{"Value":{"string":key,"attachmentsByRange":{}},"WFSerializationType":"WFTextTokenString"},"WFValue":value}
def page_value(key):
    return {"Type":"ActionOutput","OutputName":"Result","OutputUUID":script_uuid,"Aggrandizements":[
        {"Type":"WFCoercionVariableAggrandizement","CoercionItemClass":"WFDictionaryContentItem"},
        {"Type":"WFDictionaryValueVariableAggrandizement","DictionaryKey":key}]}
inp={"Type":"ExtensionInput"}
addr={"Type":"ActionOutput","OutputName":"Text","OutputUUID":address_uuid}

# Strip what is never the article before serialising: a Le Monde page is ~800 KB
# with its scripts and well under the server's 2 MB limit without them.
PAGE_JS = r"""var canonical=document.querySelector('link[rel=canonical]');
var doc=document.documentElement.cloneNode(true);
doc.querySelectorAll('script,style,noscript,svg,iframe,link,meta,template,form,nav,footer,aside,button').forEach(function(e){e.remove();});
var html=doc.outerHTML;
if(html.length>1900000){var a=document.querySelector('article')||document.body;html='<html><body><article>'+a.innerHTML+'</article></body></html>';}
completion({url:(canonical&&canonical.href)||location.href,title:document.title,content:html});"""

page = "--page" in sys.argv[2:]
if page:
    read = [{"WFWorkflowActionIdentifier":"is.workflow.actions.runjavascriptonwebpage","WFWorkflowActionParameters":{
        "WFInput":{"Value":inp,"WFSerializationType":"WFTextTokenAttachment"},
        "WFJavaScript":PAGE_JS,"UUID":script_uuid}}]
    fields=[field("url",token("",page_value("url"))),field("title",token("",page_value("title"))),field("content",token("",page_value("content")))]
    name, classes, done = "Send to Matins", ["WFSafariWebPageContentItem"], "Article added to your next issue"
else:
    read = []
    fields=[field("url",token("",inp))]
    name, classes, done = "Send link to Matins", ["WFURLContentItem","WFSafariWebPageContentItem"], "Added to your next issue"

actions=[
 {"WFWorkflowActionIdentifier":"is.workflow.actions.gettext","WFWorkflowActionParameters":{"WFTextActionText":"","UUID":address_uuid}},
 *read,
 {"WFWorkflowActionIdentifier":"is.workflow.actions.downloadurl","WFWorkflowActionParameters":{
   "WFURL":token("",addr,"save"),
   "WFHTTPMethod":"POST","ShowHeaders":False,"WFHTTPBodyType":"JSON",
   "WFJSONValues":{"Value":{"WFDictionaryFieldValueItems":fields},"WFSerializationType":"WFDictionaryFieldValue"}}},
 {"WFWorkflowActionIdentifier":"is.workflow.actions.notification","WFWorkflowActionParameters":{"WFNotificationActionTitle":"Matins","WFNotificationActionBody":done}},
]
doc={"WFWorkflowName":name,"WFWorkflowActions":actions,"WFWorkflowClientVersion":"2612.0.4","WFWorkflowMinimumClientVersion":900,"WFWorkflowMinimumClientVersionString":"900",
 "WFWorkflowHasShortcutInputVariables":True,"WFWorkflowInputContentItemClasses":classes,"WFWorkflowTypes":["ActionExtension"],
 "WFWorkflowIcon":{"WFWorkflowIconGlyphNumber":59511,"WFWorkflowIconStartColor":4274264319},
 "WFWorkflowImportQuestions":[{"ActionIndex":0,"Category":"Parameter","DefaultValue":"","ParameterKey":"WFTextActionText","Text":"Paste your Matins address (Settings → Send to Matins, it was copied for you)"}]}
plistlib.dump(doc,open(sys.argv[1],"wb"),fmt=plistlib.FMT_BINARY)
