import json,os,sys,shutil
from PIL import Image,ImageDraw
H=sys.argv[1];R=os.path.abspath(os.path.join(os.path.dirname(__file__),"..",".."))
for d in "assets headshots logos output season fonts".split():os.makedirs(f"{H}/{d}",exist_ok=True)
im=Image.new("RGBA",(1920,1080),(0,0,0,0));d=ImageDraw.Draw(im)
d.rounded_rectangle((80,700,1840,1000),40,fill=(20,40,90,230));d.rectangle((80,700,700,1000),fill=(200,30,50,240))
im.save(f"{H}/assets/lower.png")
lg=Image.new("RGBA",(400,400),(0,0,0,0));ImageDraw.Draw(lg).ellipse((20,20,380,380),fill=(240,200,0,255));lg.save(f"{H}/logos/BDN.png")
hs=Image.new("RGBA",(600,600),(90,120,160,255));ImageDraw.Draw(hs).ellipse((180,80,420,320),fill=(230,190,160,255));hs.save(f"{H}/headshots/8.png")
T=lambda i,stat,x,y,size=80,**k:dict(dict(id=i,kind="text",stat=stat,text="",prefix="",suffix="",case="",player="",x=x,y=y,font="",size=size,color="#ffffff",align="left",stroke=0,stroke_color="#000000",shadow=False,sh_color="#000000",sh_opacity=70,sh_x=10,sh_y=10,sh_blur=12,sh_spread=0),**k)
items=[T("t1","PL:NAME",740,760,70),T("t2","PL:NUMBER",390,850,180,align="center"),T("t3","PL:attack.k",740,870,60,prefix="Kills "),
 T("t4","U:SCORE",1500,760,70),T("t5","O:SCORE",1700,760,70),T("t6","CUSTOM",740,950,40,text="UBCO HEAT VOLLEYBALL"),
 T("t7","CALC",1100,870,60,formula="PL:attack.k / PL:attack.ta",decimals="3",calc_fmt="",lead0=True,suffix=" HIT%"),
 T("t8","PS:attack.k",1500,870,60,prefix="Season "),
 dict(id="p1",kind="photo",photo_src="player",player="",x=390,y=500,w=400,h=400,fit="cover",focus=30,shape="rounded",radius=40,border=0,border_color="#ffffff",opacity=100,shadow=False,sh_color="#000000",sh_opacity=70,sh_x=10,sh_y=10,sh_blur=12,sh_spread=0),
 dict(id="p2",kind="photo",photo_src="opp_logo",player="",x=1750,y=600,w=200,h=200,fit="contain",focus=30,shape="rect",radius=0,border=0,border_color="#ffffff",opacity=100,shadow=False,sh_color="#000000",sh_opacity=70,sh_x=10,sh_y=10,sh_blur=12,sh_spread=0)]
for it in items[:8]:
  for k,v in dict(formula="",decimals="1",calc_fmt="",lead0=False).items():it.setdefault(k,v)
P=dict(feed_url="file://"+R+"/tests/fixtures/mvb_ubco_vs_brandon_2026-10-23.xml",interval=60,output_dir=H+"/output",headshot_dir=H+"/headshots",logo_dir=H+"/logos",
 opp_logo="auto",our_logo="auto",our_team="ubco, bco, okanagan",running=False,folders=["Lower thirds","Scorebugs"],collapsed=[],
 graphics=[dict(name="Player card",background="lower.png",folder="Lower thirds",player="U:8",ndi=False,items=items),
  dict(name="Score bug",background="lower.png",folder="Scorebugs",player="",ndi=True,items=items[3:5]),
  dict(name="Loose graphic",background="",folder="",player="",items=[])])
json.dump(P,open(f"{H}/project.json","w"),indent=1)
_w=Image.new("RGB",(400,600),(255,255,255));ImageDraw.Draw(_w).ellipse((100,80,300,560),fill=(30,120,60));_w.save(f"{H}/web_test.jpg")   # every roster photo in flows.js (player on white)
