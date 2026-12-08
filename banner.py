"""Small dependency-free PNG masthead for the bot menu."""
import struct
import zlib
from functools import lru_cache

GLYPHS={
 'A':(14,17,17,31,17,17,17),'B':(30,17,17,30,17,17,30),
 'D':(30,17,17,17,17,17,30),'E':(31,16,16,30,16,16,31),
 'G':(14,17,16,23,17,17,15),'H':(17,17,17,31,17,17,17),
 'I':(31,4,4,4,4,4,31),'L':(16,16,16,16,16,16,31),
 'O':(14,17,17,17,17,17,14),'P':(30,17,17,30,16,16,16),
 'S':(15,16,16,14,1,1,30),'T':(31,4,4,4,4,4,4),
 'K':(17,18,20,24,20,18,17),'U':(17,17,17,17,17,17,14),'X':(17,17,10,4,10,17,17),'R':(30,17,17,30,20,18,17),
 'V':(17,17,17,17,17,10,4),' ': (0,0,0,0,0,0,0),
}

@lru_cache(maxsize=1)
def png():
    w,h=800,400
    buf=bytearray(w*h*3)
    for y in range(h):
        for x in range(w):
            t=x/w
            glow=max(0,1-((x-680)**2+(y-60)**2)/180000)
            i=(y*w+x)*3
            buf[i:i+3]=bytes((int(9+15*t+16*glow),int(18+19*t+34*glow),int(36+30*t+42*glow)))
    def rect(x0,y0,x1,y1,c):
        x0,x1=max(x0,0),min(x1,w)
        y0,y1=max(y0,0),min(y1,h)
        if x1<=x0 or y1<=y0: return
        line=bytes(c)*(x1-x0)
        for y in range(y0,y1):
            i=(y*w+x0)*3
            buf[i:i+len(line)]=line
    def text(s,x,y,scale,c):
        for ch in s:
            for dy,row in enumerate(GLYPHS.get(ch,GLYPHS[' '])):
                for dx in range(5):
                    if row & (1<<(4-dx)):
                        rect(x+dx*scale,y+dy*scale,x+(dx+1)*scale,y+(dy+1)*scale,c)
            x+=6*scale
    teal=(88,231,204)
    white=(244,248,255)
    dim=(113,158,188)
    rect(64,58,160,65,teal)
    rect(170,58,202,65,dim)
    text('ABDULLOKH',64,94,9,white)
    text('X DAVLATBEK',64,165,9,white)
    text('DIGITAL SHOP',66,243,3,teal)
    rect(66,267,734,269,dim)
    for n,x in enumerate((68,242,416,590)):
        rect(x,299,x+142,341,(21,49,75))
        rect(x,299,x+142,302,teal if n==0 else dim)
        rect(x+16,315,x+27,326,teal)
        rect(x+38,318,x+111,323,dim)
    raw=b''.join(b'\x00'+buf[y*w*3:(y+1)*w*3] for y in range(h))
    def chunk(tag,data):
        return struct.pack('>I',len(data))+tag+data+struct.pack('>I',zlib.crc32(tag+data)&0xffffffff)
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',w,h,8,2,0,0,0))+chunk(b'IDAT',zlib.compress(raw,9))+chunk(b'IEND',b'')
