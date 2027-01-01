"""Structured unit cube with six tetrahedra per voxel."""
import itertools
from time import perf_counter as T


def cube(n,path):
    # Kuhn triangulation; each of the six coordinate orders gives one tet.
    t=T()
    m=n+1
    stride=(1,m,m*m)
    orders=list(itertools.permutations(range(3)))
    count=0
    with path.open('w',encoding='ascii',newline='\n') as f:
        f.write('$MeshFormat\n2.2 0 8\n$EndMeshFormat\n$PhysicalNames\n7\n3 1 "ROCK"\n')
        for i,name in enumerate(['XMIN','XMAX','YMIN','YMAX','ZMIN','ZMAX'],2):
            f.write(f'2 {i} "{name}"\n')
        f.write(f'$EndPhysicalNames\n$Nodes\n{m**3}\n')
        for k,j,i in itertools.product(range(m),repeat=3):
            f.write(f'{1+i+m*j+m*m*k} {i/n:.17g} {j/n:.17g} {k/n:.17g}\n')
        f.write(f'$EndNodes\n$Elements\n{6*n**3+12*n**2}\n')
        # Emit all cells first, then the two kinds of exposed end triangles.
        surf=[]
        for k,j,i in itertools.product(range(n),repeat=3):
            origin=(i,j,k)
            a=1+i+m*j+m*m*k
            d=a+sum(stride)
            for u,v,w in orders:
                b=a+stride[u]
                c=d-stride[w]
                if origin[u]==n-1:
                    surf.append((3+2*u,b,c,d))
                if origin[w]==0:
                    surf.append((2+2*w,a,b,c))
                if (u-v)*(v-w)*(w-u)<0:
                    b,c=c,b
                count+=1
                f.write(f'{count} 4 2 1 1 {a} {b} {c} {d}\n')
        for tag,x,y,z in surf:
            count+=1
            f.write(f'{count} 2 2 {tag} {tag} {x} {y} {z}\n')
        f.write('$EndElements\n')
    assert count==6*n**3+12*n**2
    return T()-t
