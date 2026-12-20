"""Self-contained stress drawing; deliberately unfriendly defaults."""
import numpy as np
from matplotlib import pyplot as plt
plt.rcParams.update({'savefig.bbox':'tight','savefig.dpi':72,'pdf.fonttype':3,'ps.fonttype':3})

def make_figure():
    fig,(a,b)=plt.subplots(1,2,figsize=(7.2,3.6))
    x=np.arange(1,5)
    y=np.array([.8,1.3,1.,1.55])
    a.bar(x,y,color='#2878a5',edgecolor='#19344b',alpha=.41,linewidth=.13,label='Trial A')
    a.errorbar(x,y,.09,fmt='o-',capsize=3,elinewidth=.14,lw=.2,markeredgewidth=.25,
               color='#bc5134',alpha=.66,label='Trial B')
    a.fill_between(x,y-.12,y+.12,alpha=.18,color='orange',lw=0)
    a.grid(linewidth=.12,alpha=.24)
    a.tick_params(width=.15)
    a.set_xlabel('Time (s)')
    a.set_ylabel(r'Rate ($\mu$mol s$^{-1}$)')
    a.legend(ncol=2,loc='lower center',bbox_to_anchor=(.5,1.02),fontsize=8,framealpha=.6)
    im=b.imshow(np.arange(144).reshape((12,12)),interpolation='none',alpha=.78)
    fig.colorbar(im,ax=b,shrink=.68,label='Counts')
    b.set_title(r'Map of $\Delta I$')
    fig.tight_layout()
    return fig
