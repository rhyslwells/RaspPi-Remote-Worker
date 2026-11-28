"""
Transmission-connected plants assigned to a GSP group by hand.

This is data, not settings: a judgement, not Elexon data. config.py re-exports it as
config.TRANSMISSION_UNITS, which fetch_gsp.py reads.
"""

# Transmission-connected plants have no GSP group in Elexon's BM unit reference,
# so they are assigned by hand, by where the plant connects onshore (N is the
# SP Distribution area; P is the SSEN Hydro area, which includes Argyll, the
# Highlands, Moray, Aberdeenshire, Tayside and the islands). Fuel comes from the
# reference. Review this list: it is a judgement, not Elexon data.
TRANSMISSION_UNITS = {
    "N": [
        # Nuclear
        "T_TORN-1", "T_TORN-2",
        # Onshore wind: Ayrshire, Lanarkshire, Dumfries and Galloway, Borders, Lothians
        "T_WHILW-1", "T_WHILW-2", "T_ARCHW-1", "T_BLLA-1", "T_BLLA-2", "T_CLDCW-1", "T_CLDNW-1",
        "T_CLDSW-1", "T_DRSLW-1", "T_HADHW-1", "T_HRSTW-1", "T_KLGLW-1", "T_KLGLW-2", "T_KPMRW-1",
        "T_KYPEW-1", "T_MKHLW-1", "T_NOKYW-1", "T_NOKYW-2", "T_SOKYW-1", "T_ENHLW-1", "T_FALGW-1",
        "T_CRYRW-2", "T_CRYRW-4", "T_DNLWW-1", "T_AKGLW-2", "T_AKGLW-3", "T_TDBNW-1", "T_WHIHW-1",
        "T_HAGHW-2", "T_HAHAW-1", "T_DOUGW-1", "T_DWEXW-1", "T_DALQW-1", "T_CUMHW-1", "T_CUMHW-2",
        "T_KENNW-1", "T_MIDMW-1", "T_GLWSW-1", "T_GNAPW-1", "T_AFTOW-1", "T_BENBW-1", "T_BLKWW-1",
        "T_CRDEW-1", "T_CRDEW-2", "T_EWHLW-1", "T_PLOEW-1", "T_PRSTW-1", "T_SANQW-1", "T_SAKNW-1",
        "T_WDRGW-1", "T_WISTW-2", "T_MYGPW-1", "T_BROCW-1", "T_TWSHW-1",
        # Offshore wind connecting in East Lothian
        "T_NNGAO-1", "T_NNGAO-2", "T_INCWO-1", "T_INCWO-2", "T_INCWO-3", "T_INCWO-4",
        # Batteries
        "T_COALB-1", "T_COALB-2", "T_COALB-3", "T_COALB-4", "T_COALB-5", "T_COYLB-1", "T_NLSTB-1",
        "T_WISHB-1", "T_HRSTB-1",
    ],
    "P": [
        # Gas, pumped storage
        "T_PEHE-1", "T_CRUA-1", "T_CRUA-2", "T_CRUA-3", "T_CRUA-4", "T_FOYE-1", "T_FOYE-2",
        # Hydro
        "M_CAS-BEU01", "M_CAS-CLU01", "M_CAS-CON01", "M_CAS-GAR01", "M_CAS-KIL01", "M_CAS-MOR01",
        "M_SLOY-1", "M_SLOY-4", "T_SLOY-2", "T_SLOY-3", "T_ERRO-1", "T_ERRO-2", "T_ERRO-3",
        "T_FASN-1", "T_FASN-2", "T_FINL-1", "T_GLNDO-1", "T_NANT-1",
        # Onshore wind
        "T_ACHRW-1", "T_BDCHW-1", "T_BEINW-1", "T_BHLAW-1", "T_CGTHW-1", "T_COUWW-1", "T_CREAW-1",
        "T_CRGHW-1", "T_CRMLW-1", "T_DOREW-1", "T_DOREW-2", "T_DUNGW-1", "T_EDINW-1", "T_FARR-1",
        "T_FARR-2", "T_FSDLW-1", "T_GLNKW-1", "T_GORDW-1", "T_GORDW-2", "T_HALSW-1", "T_KILBW-1",
        "T_LCLTW-1", "T_LIMKW-1", "T_MILWW-1", "T_STLGW-1", "T_STLGW-2", "T_STLGW-3", "T_STRNW-1",
        "T_VKNGW-1", "T_VKNGW-2", "T_VKNGW-3", "T_VKNGW-4",
        # Offshore wind
        "T_ABRBO-1", "T_BEATO-1", "T_BEATO-2", "T_BEATO-3", "T_BEATO-4", "T_MOWEO-1", "T_MOWEO-2",
        "T_MOWEO-3", "T_MOWWO-1", "T_MOWWO-2", "T_MOWWO-3", "T_MOWWO-4", "T_SGRWO-1", "T_SGRWO-2",
        "T_SGRWO-3", "T_SGRWO-4", "T_SGRWO-5", "T_SGRWO-6",
        # Batteries
        "T_BLHLB-1", "T_BLHLB-2", "T_BLHLB-3", "T_BLHLB-4",
    ],
}
