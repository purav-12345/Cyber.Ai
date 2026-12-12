"use client"
import { HoveredLink, Menu, MenuItem, ProductItem } from "../components/ui/navbar-menu";
import React, { useState, useEffect, useRef } from 'react'
import { motion } from 'framer-motion'
import { Shield, ChevronDown, Search, MessageSquare, User, Eye, EyeOff, Lock, Unlock, Globe, Server } from 'lucide-react'
import { Boxes } from "../components/ui/background-boxes";
import { cn } from "@/lib/utils";
import  Button  from "@/components/Button"
import Button2 from "@/components/Button2"
import { Input } from "@/components/ui/input"
import { useUser, UserButton, SignUp } from "@/lib/auth";
import { useRouter } from 'next/navigation';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { SignIn } from "@/lib/auth";
import Logo from "../lib/CyberGuard AI.png"
import Image from "next/image";
import Link from "next/link";
const DigitalRain = () => {
  const canvasRef = useRef<HTMLCanvasElement>(null)

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return

    const ctx = canvas.getContext('2d')
    if (!ctx) return

    canvas.width = window.innerWidth
    canvas.height = window.innerHeight

    const fontSize = 14
    const columns = canvas.width / fontSize

    const drops: number[] = []
    for (let i = 0; i < columns; i++) {
      drops[i] = 1
    }

    const draw = () => {
      ctx.fillStyle = 'rgba(0, 0, 0, 0.05)'
      ctx.fillRect(0, 0, canvas.width, canvas.height)

      ctx.fillStyle = '#0f0'
      ctx.font = `${fontSize}px monospace`

      for (let i = 0; i < drops.length; i++) {
        const text = String.fromCharCode(Math.random() * 128)
        ctx.fillText(text, i * fontSize, drops[i] * fontSize)

        if (drops[i] * fontSize > canvas.height && Math.random() > 0.975) {
          drops[i] = 0
        }

        drops[i]++
      }
    }

    const interval = setInterval(draw, 33)

    const handleResize = () => {
      canvas.width = window.innerWidth
      canvas.height = window.innerHeight
    }

    window.addEventListener('resize', handleResize)

    return () => {
      clearInterval(interval)
      window.removeEventListener('resize', handleResize)
    }
  }, [])

  return <canvas ref={canvasRef} className="fixed top-0 left-0 w-full h-full -z-10" />
}

export default function LandingPage() {
  const { isSignedIn, user, isLoaded } = useUser();
  const router = useRouter();
  const [showPassword, setShowPassword] = useState(false)
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')

  const handleLogin = (e: React.FormEvent) => {
    e.preventDefault()
    // Handle login logic here
    console.log('Login attempted with:', email, password)
  }

  return (
    <div className="min-h-screen relative w-full overflow-hidden  rounded-lg bg-[conic-gradient(at_bottom_right,_var(--tw-gradient-stops))] from-teal-300 via-blue-300 to-white">
    <div className=" inset-0 w-full h-full  pointer-events-none" />
    <Boxes />

      <div className="relative z-10">
        {/* Navigation */}
        
        <div className=" w-full flex items-center justify-center">
        <Navbar className="top-2" />
        </div>

        {/* Main Content */}
        <main className="max-w-7xl mx-auto py-12 px-4 sm:px-6 lg:px-8 pt-36">
          <div className="grid grid-cols-1 md:grid-cols-5  gap-12 items-center">
            {/* Left Column */}
            <div className='max-w-4xl col-span-3'>
              <motion.h1 
                className="text-3xl md:text-5xl font-bold mb-4 bg-clip-text text-transparent bg-gradient-to-r from-blue-400 to-purple-600"
                initial={{ opacity: 0, y: 20 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.5 }}
              >
                Unbreakable security.<br />
                It&apos;s possible. It&apos;s Cyber.AI.
              </motion.h1>
              <motion.p 
                className="text-xl text-gray-800 mb-8"
                initial={{ opacity: 0, y: 20 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.5, delay: 0.2 }}
              >
                Navigate your digital infrastructure with our AI-driven cybersecurity assessment bot and stay ahead in the ever evolving cyber landscape.
              </motion.p>
              <motion.div 
                className="space-x-4"
                initial={{ opacity: 0, y: 20 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.5, delay: 0.4 }}
              >
                <Button />
                <Button2/>
              </motion.div>
            </div>

            {/* Right Column */}
            
            <div className="md:col-span-2">
              <SignIn redirectUrl="/documents" />
            </div>
           
          </div>

          {/* Features Section */}
          <motion.div 
            className="mt-24 grid grid-cols-1 md:grid-cols-3 gap-8"
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.5, delay: 0.6 }}
          >
            {[
              { icon: Lock, title: "Advanced Encryption", description: "Military-grade encryption to protect your sensitive data." },
              { icon: Globe, title: "Global Threat Intelligence", description: "Real-time updates on emerging cyber threats worldwide." },
              { icon: Server, title: "Secure Infrastructure", description: "Robust and resilient infrastructure to withstand attacks." }
            ].map((feature, index) => (
              <div key={index} className="bg-white bg-opacity-80 backdrop-blur-sm p-6 rounded-lg border border-gray-700 hover:border-blue-500 transition-colors duration-300">
                <feature.icon className="w-12 h-12 text-blue-500 mb-4" />
                <h3 className="text-xl font-semibold mb-2">{feature.title}</h3>
                <p className="text-gray-400">{feature.description}</p>
              </div>
            ))}
          </motion.div>
        </main>

        {/* Footer */}
        <footer className="bg-white bg-opacity-80 backdrop-blur-sm mt-24 py-12 border-t border-gray-700">
          <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
            <div className="grid grid-cols-2 md:grid-cols-4 gap-8">
              <div>
                <h4 className="text-lg font-semibold mb-4">Assess</h4>
                <ul className="space-y-2">
                  <li><Link href="/documents" className="text-gray-600 hover:text-blue-600">Documents</Link></li>
                  <li><Link href="/assessment" className="text-gray-600 hover:text-blue-600">Assessment</Link></li>
                  <li><Link href="/coverage" className="text-gray-600 hover:text-blue-600">Coverage</Link></li>
                  <li><Link href="/chat" className="text-gray-600 hover:text-blue-600">Ask your policies</Link></li>
                </ul>
              </div>
              <div>
                <h4 className="text-lg font-semibold mb-4">Act</h4>
                <ul className="space-y-2">
                  <li><Link href="/risk" className="text-gray-600 hover:text-blue-600">Risk in money</Link></li>
                  <li><Link href="/plan" className="text-gray-600 hover:text-blue-600">Remediation plan</Link></li>
                  <li><Link href="/reports" className="text-gray-600 hover:text-blue-600">Reports</Link></li>
                  <li><Link href="/readiness" className="text-gray-600 hover:text-blue-600">Compliance readiness</Link></li>
                </ul>
              </div>
              <div>
                <h4 className="text-lg font-semibold mb-4">Watch</h4>
                <ul className="space-y-2">
                  <li><Link href="/intel" className="text-gray-600 hover:text-blue-600">Threat intel</Link></li>
                  <li><Link href="/threats" className="text-gray-600 hover:text-blue-600">Attack techniques</Link></li>
                  <li><Link href="/vendors" className="text-gray-600 hover:text-blue-600">Vendor risk</Link></li>
                  <li><Link href="/history" className="text-gray-600 hover:text-blue-600">Progress</Link></li>
                </ul>
              </div>
              <div>
                <h4 className="text-lg font-semibold mb-4">Project</h4>
                <ul className="space-y-2">
                  <li><a href="https://github.com/purav-12345/Cyber.Ai" target="_blank" rel="noreferrer" className="text-gray-600 hover:text-blue-600">GitHub</a></li>
                  <li><a href="https://github.com/purav-12345/Cyber.Ai#model-performance" target="_blank" rel="noreferrer" className="text-gray-600 hover:text-blue-600">Model performance</a></li>
                  <li><a href="https://cyberai-api-coding-7d55.vercel.app/docs" target="_blank" rel="noreferrer" className="text-gray-600 hover:text-blue-600">API docs</a></li>
                </ul>
              </div>
            </div>
            <div className="mt-8 pt-8 border-t border-gray-700 text-center text-gray-400">
              <p>Cyber.AI: an AI-assisted cybersecurity assessment. Open source on GitHub.</p>
            </div>
          </div>
        </footer>
      </div>
    </div>
  )
}


import {
  Sheet,
  SheetContent,
  SheetTrigger,
} from "@/components/ui/sheet"


function Navbar({ className }: { className?: string }) {
  return (
    <nav
      className={cn(
        "fixed top-0 left-0 right-0 z-50 bg-white shadow-sm px-10 rounded-lg ",
        className
      )}
    >
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 px-10" >
        <div className="flex justify-between items-center h-16">
          <Link href="/" className="flex items-center space-x-2">
            <Shield className="w-8 h-8 text-blue-600" />
            <span className="font-extrabold text-blue-700 text-xl">Cyber.AI</span>
          </Link>
          
          <div className="hidden md:flex items-center space-x-6 font-semibold">
            <Link href="/documents">Documents</Link>
            <Link href="/assessment">Assessment</Link>
            <Link href="/coverage">Coverage</Link>
            <Link href="/risk">Risk</Link>
            <a href="https://github.com/purav-12345/Cyber.Ai" target="_blank" rel="noreferrer">GitHub</a>
            <Link href="/documents" className="rounded-md bg-blue-600 px-4 py-2 text-white hover:bg-blue-700">Open the app</Link>
          </div>
          
         
          
         
        </div>
      </div>
    </nav>
  )
}